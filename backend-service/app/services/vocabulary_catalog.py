"""Concurrency-safe vocabulary upsert for the content-agent ETL pipeline.

Design:
* Never loads the full vocabulary table — only queries keys present in the
  current artifact.
* Uses SELECT … FOR UPDATE to lock matching rows before any write, preventing
  lost-update races between concurrent apply jobs.
* INSERT … ON CONFLICT DO NOTHING handles duplicate inserts from concurrent
  transactions; a follow-up SELECT re-fetches rows inserted by others.
* Curated fields (non-blank definition, non-null translation, pronunciation,
  audio_url) are never overwritten by content-agent data.
* The exception is a row a learner added (``content_status == "user"``): their
  text is not curated, so the course's text takes the row over, also when the
  course reaches the row through its sense rather than its part of speech.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.vocabulary import USER_WORD_STATUS
from app.models.vocabulary import VocabularyItem, discovery_columns


def _catalogue_tags(item: dict[str, Any]) -> dict[str, list[str]]:
    return {
        "source": ["content-agent", item.get("source_name", "generated")],
        "topic": [item.get("topic", "general")],
    }


def _sense(definition: str | None) -> str | None:
    """What uq_vocab_word_sense compares; None for a placeholder, which is no sense."""
    text = (definition or "").strip()
    if not text or text.startswith(("A user-saved word:", "Seeded from crawled lesson context")):
        return None
    return text.lower()


def normalize_word(word: str) -> str:
    """Canonical form for matching: NFKC → casefold → strip apostrophes/hyphens → collapse whitespace."""
    normalized = unicodedata.normalize("NFKC", word)
    normalized = (
        normalized.casefold()
        .replace("’", "'")  # right single quotation mark → apostrophe
        .replace("‘", "'")  # left single quotation mark → apostrophe
        .replace("–", "-")       # en dash → hyphen
        .replace("—", "-")       # em dash → hyphen
        .replace("‑", "-")       # non-breaking hyphen → hyphen
    )
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def publish_user_card(
    row: VocabularyItem,
    *,
    definition: str,
    translation: dict[str, Any] | None,
    level: str | None,
    pronunciation: str | None,
    tags: Any,
) -> None:
    """Make a learner's private card catalogue content, so nobody else sees what they typed."""
    row.definition = definition
    row.translation = translation
    row.difficulty_level = level or row.difficulty_level
    row.pronunciation = pronunciation or row.pronunciation
    row.tags = tags
    row.content_status = "unverified"


def _publish_from(row: VocabularyItem, item: dict[str, Any]) -> None:
    publish_user_card(
        row,
        definition=item["definition"],
        translation=item.get("translation"),
        level=item.get("difficulty_level"),
        pronunciation=item.get("pronunciation"),
        tags=_catalogue_tags(item),
    )


async def upsert_vocabulary_batch(
    session: AsyncSession,
    vocab_items: list[dict[str, Any]],
) -> dict[tuple[str, str], uuid.UUID]:
    """Batch-upsert vocabulary items and return a stable ``(word_key, pos) → id`` map.

    Parameters
    ----------
    session:
        Active async SQLAlchemy session (must be inside an open transaction).
    vocab_items:
        Each dict must have ``word`` (raw), ``part_of_speech``, ``definition``,
        and optionally ``translation``, ``pronunciation``, ``audio_url``,
        ``difficulty_level``, ``topic``, ``source_name``.

    Returns
    -------
    dict mapping ``(normalized_word, part_of_speech)`` → ``vocabulary_item.id``.
    """
    if not vocab_items:
        return {}

    # --- Step 1: Build canonical key set (de-duplicate within batch) ----------
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for item in vocab_items:
        key = (normalize_word(item["word"]), item["part_of_speech"])
        if key not in seen:
            seen[key] = item

    keys = list(seen.keys())
    norm_words = {k[0] for k in keys}
    pos_values = {k[1] for k in keys}

    # --- Step 2: Lock existing rows (FOR UPDATE) so concurrent writers wait ---
    # Every part of speech of these words: a sense is shared across them.
    # SQLite doesn't support FOR UPDATE; skip locking for test environments.
    dialect = session.bind.dialect.name if session.bind else "postgresql"  # type: ignore[union-attr]

    lock_q = (
        select(VocabularyItem)
        .where(func.lower(VocabularyItem.word).in_(norm_words))
        .order_by(VocabularyItem.id)
    )
    if dialect == "postgresql":
        lock_q = lock_q.with_for_update().execution_options(populate_existing=True)

    cards = (await session.scalars(lock_q)).all()
    existing: dict[tuple[str, str], VocabularyItem] = {
        key: row for row in cards if (key := (normalize_word(row.word), row.part_of_speech)) in seen
    }
    senses: dict[tuple[str, str], VocabularyItem | tuple[str, str]] = {
        (normalize_word(row.word), sense): row for row in cards if (sense := _sense(row.definition))
    }
    # A key whose definition another card of the same word already has is that sense:
    # link to it, because uq_vocab_word_sense refuses a second copy.
    twins: dict[tuple[str, str], VocabularyItem | tuple[str, str]] = {}
    claimed = set(existing.values())

    async def link(key: tuple[str, str], holder: VocabularyItem | tuple[str, str]) -> None:
        twins[key] = holder
        if isinstance(holder, VocabularyItem) and holder.content_status == USER_WORD_STATUS:
            _publish_from(holder, seen[key])
            # A key with no row of its own leaves (word, pos) free for this card.
            if key not in existing and holder not in claimed:
                holder.part_of_speech = key[1]
            await session.flush()

    # --- Step 3: Update curated fields on existing rows (never overwrite non-blank) ---
    for key, item in seen.items():
        row = existing.get(key)
        if row is None:
            continue
        private = row.content_status == USER_WORD_STATUS and bool(item.get("definition"))
        if private or not (row.definition or "").strip():
            sense = _sense(item.get("definition"))
            holder = senses.get((key[0], sense)) if sense else None
            if holder is not None and holder is not row:
                await link(key, holder)
                continue
            senses.pop((key[0], _sense(row.definition)), None)
            if private:
                _publish_from(row, item)
            else:
                row.definition = item.get("definition") or ""
            if sense:
                senses[(key[0], sense)] = row
            # One row at a time, so a released sense is free before another row takes it.
            await session.flush()
        if row.translation is None:
            translation = item.get("translation")
            if translation:
                row.translation = translation
        if not row.pronunciation:
            row.pronunciation = item.get("pronunciation")
        if not row.audio_url:
            row.audio_url = item.get("audio_url")
    await session.flush()

    # --- Step 4: Insert missing rows (ON CONFLICT DO NOTHING on PostgreSQL) ---
    missing_keys: list[tuple[str, str]] = []
    for key in keys:
        if key in existing:
            continue
        sense = _sense(seen[key].get("definition"))
        holder = senses.get((key[0], sense)) if sense else None
        if holder is not None:
            await link(key, holder)
            continue
        if sense:
            senses[(key[0], sense)] = key  # first key of this sense in the batch
        missing_keys.append(key)
    if missing_keys:
        if dialect == "postgresql":
            rows_to_insert = []
            for key in missing_keys:
                item = seen[key]
                rows_to_insert.append(
                    {
                        "id": uuid.uuid4(),
                        "word": key[0],
                        **discovery_columns(key[0]),
                        "definition": item.get("definition") or "",
                        "translation": item.get("translation"),
                        "pronunciation": item.get("pronunciation"),
                        "audio_url": item.get("audio_url"),
                        "part_of_speech": key[1],
                        "difficulty_level": item.get("difficulty_level") or "A1",
                        "tags": _catalogue_tags(item),
                    }
                )
            stmt = pg_insert(VocabularyItem).values(rows_to_insert)
            stmt = stmt.on_conflict_do_nothing(
                index_elements=["word", "part_of_speech"]
            )
            await session.execute(stmt)
            await session.flush()
        else:
            # SQLite fallback (tests): insert one by one, ignore IntegrityError
            from sqlalchemy.exc import IntegrityError

            for key in missing_keys:
                item = seen[key]
                new_row = VocabularyItem(
                    word=key[0],
                    definition=item.get("definition") or "",
                    translation=item.get("translation"),
                    pronunciation=item.get("pronunciation"),
                    audio_url=item.get("audio_url"),
                    part_of_speech=key[1],
                    difficulty_level=item.get("difficulty_level") or "A1",
                    tags=_catalogue_tags(item),
                )
                session.add(new_row)
                try:
                    await session.flush()
                except IntegrityError:
                    await session.rollback()

    # --- Step 5: Re-select to get stable IDs for all keys --------------------
    final_rows = (
        await session.scalars(
            select(VocabularyItem).where(
                func.lower(VocabularyItem.word).in_(norm_words),
                VocabularyItem.part_of_speech.in_(pos_values),
            )
        )
    ).all()

    identity: dict[tuple[str, str], uuid.UUID] = {
        (normalize_word(row.word), row.part_of_speech): row.id
        for row in final_rows
    }
    for key, twin in twins.items():
        identity[key] = identity[twin] if isinstance(twin, tuple) else twin.id
    return identity
