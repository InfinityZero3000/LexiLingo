"""Preview or import a checkout's dictionary. See docs/vocabulary-live.md."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

import httpx
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal, close_db
from app.crud.vocabulary import USER_WORD_STATUS, vocabulary_crud
from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem
from app.services.vocabulary_audio import fill_media, lookup
from app.services.vocabulary_catalog import publish_user_card
from app.services.vocabulary_import_gate import import_gaps, known
from app.services.vocabulary_translation import (
    LOCALES,
    GroqFatal,
    GroqRetryable,
    groq_keys,
    merge_result,
    real_definition,
    request_translations,
)
from scripts.vocabulary_sources import REFERENCE_SOURCES, iter_words

SENSE_KEYS = (*LOCALES, "en", "definitions", "examples", "glosses")


def eligible(row):
    word = row["word"]
    return bool(
        word
        and len(word) <= 255
        and (row.get("definition") or "").strip().casefold() != word.casefold()
        and vocabulary_crud.normalize_word(word) == word
        and row.get("pos") in {p.value for p in PartOfSpeech}
        and row.get("level") in {d.value for d in DifficultyLevel}
        and vocabulary_crud.has_reviewable_definition(real_definition(row.get("definition")))
    )


async def upsert(db, row):
    """One committed card. Respect existing senses, reviews and editorial changes."""
    if import_gaps(row):
        return "incomplete", None
    word = row["word"]
    pos = PartOfSpeech(row["pos"])
    await vocabulary_crud.lock_word(db, word)
    item = await db.scalar(
        select(VocabularyItem)
        .where(func.lower(VocabularyItem.word) == word, VocabularyItem.part_of_speech == pos)
        .order_by(VocabularyItem.id)
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    holder = await db.scalar(
        select(VocabularyItem)
        .where(
            func.lower(VocabularyItem.word) == word,
            func.lower(func.trim(VocabularyItem.definition)) == row["definition"].strip().lower(),
        )
        .order_by(VocabularyItem.content_status == USER_WORD_STATUS, VocabularyItem.id)
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if holder is not None and holder is not item and (
        item is None
        or item.content_status == USER_WORD_STATUS
        or not vocabulary_crud.has_reviewable_definition(real_definition(item.definition))
    ):
        if holder.content_status != USER_WORD_STATUS or (
            item is not None and item.content_status != USER_WORD_STATUS
        ):
            # Same sense already filed under another part of speech: a second card is a duplicate.
            await db.commit()
            return "duplicate_sense", None
        if item is None:
            holder.part_of_speech = pos
        item = holder
    new = item is None
    if not new and item.content_status == USER_WORD_STATUS:
        publish_user_card(
            item,
            definition=row["definition"],
            translation=None,
            level=DifficultyLevel(row["level"]),
            pronunciation=row["pronunciation"],
            tags=["catalog-import"],
        )
    if new:
        item = VocabularyItem(
            word=word,
            part_of_speech=pos,
            difficulty_level=DifficultyLevel(row["level"]),
            definition=row["definition"],
            tags=["catalog-import"],
        )
        db.add(item)
    if not vocabulary_crud.has_reviewable_definition(real_definition(item.definition)):
        item.definition = row["definition"]
    if item.definition.strip() != row["definition"].strip():
        replaces = (row.get("replaces") or "").strip()
        if not replaces or item.definition.strip() != replaces or holder not in (None, item):
            # End the row lock and keep a different sense out of --translate: an admin edit
            # (definition no longer the one the deck replaces) or another card's sense.
            await db.commit()
            return "conflict", None
        # A reviewed correction of the sense this card still has: its translations described
        # the old meaning, so they go with it.
        item.definition = row["definition"]
        item.translation = {
            k: v for k, v in (item.translation or {}).items() if k not in SENSE_KEYS
        }
    _, tr = merge_result(item.definition, item.translation, known(row), False, word)
    tr.setdefault("catalog_source", row["source"])
    if row.get("dictionary_source"):
        tr.setdefault("dictionary_source", row["dictionary_source"])
        tr.setdefault("dictionary_license", row["dictionary_license"])
    item.translation = tr
    if len(row.get("pronunciation", "")) <= 100:
        fill_media(item, row)
    changed = db.is_modified(item)
    await db.commit()
    return "created" if new else "updated" if changed else "unchanged", item.id


async def run(args):
    root = Path(__file__).resolve().parents[2]
    rows = {r["word"]: r for r in iter_words(root)}
    if args.word:
        selected = list(dict.fromkeys(w.strip().lower() for w in args.word))
        batch = [rows.get(w, {"word": w, "source": "dictionaryapi.dev"}) for w in selected]
    else:
        batch = list(rows.values())
    stats = Counter()
    warnings: list[dict] = []
    async with httpx.AsyncClient() as client:
        for row in batch[args.offset : args.offset + args.limit]:
            if args.level:
                row["level"] = args.level
            if args.crawl:
                if stats["requests"]:
                    await asyncio.sleep(1)
                stats["requests"] += 1
                try:
                    data = await lookup(client, row["word"], row.get("pos", ""))
                except httpx.HTTPStatusError as error:
                    if error.response.status_code == 429:
                        print(json.dumps(dict(stats)))
                        raise SystemExit(
                            "Dictionary rate limit reached. Retry this range later."
                        ) from error
                    stats["http_error"] += 1
                    data = {}
                except httpx.HTTPError:
                    stats["http_error"] += 1
                    data = {}
                if data.get("audio_url"):
                    stats["recordings"] += 1
                    row.update(audio_url=data["audio_url"], audio_credit=data["audio_credit"])
                if not row.get("pronunciation"):
                    row["pronunciation"] = data.get("pronunciation", "")
                if (
                    not row.get("definition")
                    and data.get("definition")
                    and data.get("dictionary_license")
                ):
                    row.update(data)
            if not eligible(row):
                stats["needs_review"] += 1
                continue
            stats["eligible"] += 1
            if row.get("source") in REFERENCE_SOURCES and not row.get("reviewed"):
                # Seeds choose the words; a reference gloss alone is not a reviewed sense.
                stats["unreviewed_reference"] += 1
                warnings.append({"word": row["word"], "status": "unreviewed_reference"})
                continue
            # Groq fills translations and an example, nothing else: skip rows it cannot complete.
            gaps = import_gaps(row)
            if args.translate and gaps and all(g.startswith(TRANSLATABLE) for g in gaps):
                await translate_row(client, row, stats)
                if import_gaps(row):
                    # Pace Groq: without it, cooling keys fail every remaining row at once.
                    await asyncio.sleep(6)
            gaps = import_gaps(row)
            if gaps:
                stats["incomplete"] += 1
                warnings.append({"word": row["word"], "missing": gaps})
                continue
            stats["complete"] += 1
            if args.apply:
                async with AsyncSessionLocal() as db:
                    status, _ = await upsert(db, row)
                stats[status] += 1
                if status in ("conflict", "duplicate_sense"):
                    warnings.append({"word": row["word"], "status": status})
    print(json.dumps(dict(stats), indent=2))
    report(warnings, args.report)


TRANSLATABLE = ("gloss.", "definition.", "example")


def report(warnings: list[dict], path: Path | None) -> None:
    """Rows that were not imported, and why, so nobody mistakes a skip for an import."""
    if path:
        path.write_text("".join(json.dumps(w, ensure_ascii=False) + "\n" for w in warnings))
    if not warnings:
        return
    print(f"WARNING: {len(warnings)} rows not imported"
          + (f", all listed in {path}" if path else "; pass --report FILE for the full list"),
          file=sys.stderr)
    for w in warnings[:20]:
        print("  " + json.dumps(w, ensure_ascii=False), file=sys.stderr)


async def translate_row(client: httpx.AsyncClient, row: dict, stats: Counter) -> None:
    """Fill the row's missing translations with Groq before the gate, never after a write."""
    current = {
        **{k: row.get(k) or "" for k in LOCALES},
        "definitions": row.get("definitions") or {},
        "examples": row.get("examples") or [],
    }
    ask = {"id": row["word"], "word": row["word"], "part_of_speech": row["pos"],
           "definition": row["definition"], "translation": current}
    try:
        answer = (await request_translations(client, [ask])).get(row["word"], {})
    except (GroqRetryable, GroqFatal) as error:
        stats["translation_failed"] += 1
        print(f"translation failed for {row['word']}: {error}", file=sys.stderr)
        return
    _, tr = merge_result(row["definition"], current, answer, False, row["word"])
    row.update({k: tr.get(k, "") for k in LOCALES}, definitions=tr.get("definitions") or {},
               examples=tr.get("examples") or [])
    stats["translated"] += 1


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="commit to configured DB")
    parser.add_argument(
        "--crawl", action="store_true", help="contact Dictionary API for this range"
    )
    parser.add_argument("--translate", action="store_true", help="use Groq to fill gaps")
    parser.add_argument(
        "--word", action="append", help="select or discover one headword, repeatable"
    )
    parser.add_argument("--level", choices=[d.value for d in DifficultyLevel])
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=100000)
    parser.add_argument("--report", type=Path, help="write every row not imported, as JSONL")
    args = parser.parse_args()
    if args.limit < 1 or args.offset < 0 or (args.level and not args.word):
        parser.error("Use positive limit, nonnegative offset and --level only with --word")
    if args.translate and not (args.apply and groq_keys()):
        parser.error("--translate requires --apply and GROQ_API_KEY or GROQ_API_KEYS")
    if (args.crawl or args.translate) and min(
        args.limit, len(args.word) if args.word else args.limit
    ) > 100:
        parser.error("Select up to 100 external lookups at a time with --limit and --offset")
    try:
        await run(args)
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
