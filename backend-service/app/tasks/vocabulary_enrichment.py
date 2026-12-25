"""Celery tasks: finish translations for saved words, and export the private reference corpus."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_db, engine
from app.services import reference_content
from app.services.vocabulary_translation import (
    GroqFatal,
    GroqRetryable,
    IncompleteScan,
    enrich_item,
    find_incomplete_ids,
    release_pending,
    standalone_redis,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 5
BACKOFF_BASE_S = 60
BACKOFF_CAP_S = 1800


def retry_countdown(retries: int, hint: float | None = None) -> int:
    """Exponential backoff 60s, 120s, ... capped at 30 min; Groq's own hint wins when longer."""
    backoff = min(BACKOFF_BASE_S * 2**retries, BACKOFF_CAP_S)
    return int(min(max(backoff, hint or 0), BACKOFF_CAP_S))


@celery_app.task(
    bind=True,
    name="app.tasks.vocabulary_enrichment.enrich_vocabulary_item",
    max_retries=MAX_RETRIES,
)
def enrich_vocabulary_item(self, item_id: str) -> dict:
    """Fill the missing translations of one vocabulary item; idempotent."""
    if not settings.VOCAB_AUTO_TRANSLATE_ENABLED:
        return {"status": "disabled"}
    try:
        status, hint = asyncio.run(_enrich_one(item_id))
    except Exception:  # noqa: BLE001 - a bad item must not poison the queue
        logger.exception("Vocabulary enrichment crashed for %s", item_id)
        _release(item_id)
        return {"status": "failed"}
    if status not in ("retry", "partial"):
        _release(item_id)
        return {"status": status}
    if self.request.retries >= self.max_retries:
        logger.warning("Vocabulary enrichment gave up on %s (%s); the sweep will retry later", item_id, status)
        _release(item_id)
        return {"status": "gave_up"}
    raise self.retry(countdown=retry_countdown(self.request.retries, hint))


def _release(item_id: str) -> None:
    """Clear the queue-dedup marker on its own loop so it works whatever asyncio.run is doing."""
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(release_pending(item_id))
    except Exception:  # noqa: BLE001
        logger.warning("Could not clear enrichment marker for %s", item_id)
    finally:
        loop.close()


async def _enrich_one(item_id: str) -> tuple[str, float | None]:
    try:
        async with AsyncSessionLocal() as db:
            outcome = await enrich_item(db, uuid.UUID(item_id))
        return outcome.status, None
    except GroqRetryable as exc:
        logger.info("Groq not ready for %s: %s", item_id, exc)
        return "retry", exc.retry_after
    except GroqFatal as exc:
        logger.error("Vocabulary enrichment refused for %s: %s", item_id, exc)
        return "failed", None
    finally:
        await close_db()


@celery_app.task(name="app.tasks.vocabulary_enrichment.enrich_incomplete_vocabulary")
def enrich_incomplete_vocabulary() -> dict:
    """Enrich up to VOCAB_ENRICH_SWEEP_BATCH incomplete items, oldest first, one request at a time."""
    if not settings.VOCAB_AUTO_TRANSLATE_ENABLED:
        return {"status": "disabled"}
    return asyncio.run(
        _sweep(settings.VOCAB_ENRICH_SWEEP_BATCH, settings.VOCAB_ENRICH_DELAY_SECONDS)
    )


# The clean mark: "every incomplete row has updated_at >= this instant". A row only becomes
# incomplete by being written, and every ORM write and the JSON importer's upsert set
# updated_at, so later runs read only rows from the mark on. Known exceptions, caught by the
# full pass the 6 h TTL forces: raw SQL that changes gap columns without touching updated_at
# (migrations), rows whose updated_at is NULL (read on full passes only), and a change to what
# item_gaps counts as complete (bump the key version then).
CLEAN_MARK_KEY = "vocab:enrich:clean_since:v1"
FULL_PASS_EVERY_S = 6 * 3600
# The ORM stamps updated_at at flush; a row committed this long after its flush, and after the
# scan, would sit just under the mark.
CLEAN_MARK_MARGIN = timedelta(minutes=10)


async def _read_clean_mark(redis: Any | None) -> datetime | None:
    if redis is None:
        return None
    try:
        raw = await redis.get(CLEAN_MARK_KEY)
        return datetime.fromisoformat(raw) if raw else None
    except Exception as exc:  # noqa: BLE001 - without the mark the sweep is a full pass
        logger.warning("Vocabulary sweep mark unreadable: %s", type(exc).__name__)
        return None


async def _write_clean_mark(redis: Any | None, mark: datetime, full_pass: bool) -> None:
    if redis is None:
        return
    try:
        if full_pass:
            await redis.set(CLEAN_MARK_KEY, mark.isoformat(), ex=FULL_PASS_EVERY_S)
        else:
            # xx: an expired mark means a full pass is due, never an immortal key.
            await redis.set(CLEAN_MARK_KEY, mark.isoformat(), keepttl=True, xx=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Vocabulary sweep mark not saved: %s", type(exc).__name__)


def next_clean_mark(scan: IncompleteScan, started: datetime, since: datetime | None) -> datetime | None:
    """Where the next run may start, or None when this scan cannot vouch for anything before it."""
    if not scan.exhausted or scan.has_null_updated_at:
        return None
    mark = started - CLEAN_MARK_MARGIN
    # A row that stays incomplete keeps the mark at its own updated_at instead of disabling it.
    if scan.oldest_updated_at is not None:
        mark = min(mark, scan.oldest_updated_at)
    return max(mark, since) if since is not None else mark


async def _sweep(limit: int, delay: float) -> dict:
    stats: dict[str, Any] = {"candidates": 0, "enriched": 0, "partial": 0, "stopped": None, "scope": "full"}
    started = datetime.now(UTC)
    redis = None
    try:
        try:
            redis = standalone_redis()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vocabulary sweep without Redis: %s", type(exc).__name__)
        since = await _read_clean_mark(redis)
        if since is not None:
            stats["scope"] = "since_clean"
        async with AsyncSessionLocal() as db:
            scan = await find_incomplete_ids(db, limit, since=since)
        ids = scan.ids
        stats["candidates"] = len(ids)
        mark = next_clean_mark(scan, started, since)
        if mark is not None:
            await _write_clean_mark(redis, mark, full_pass=since is None)
        if not ids:
            logger.info("Vocabulary enrichment sweep: %s", stats)
            return stats
        async with httpx.AsyncClient() as client:
            for item_id in ids:
                try:
                    async with AsyncSessionLocal() as db:
                        outcome = await enrich_item(db, item_id, client)
                except (GroqRetryable, GroqFatal) as exc:
                    stats["stopped"] = str(exc)
                    break
                if outcome.status == "enriched":
                    stats["enriched"] += 1
                elif outcome.status == "partial":
                    stats["partial"] += 1
                if outcome.status in ("enriched", "partial") and delay:
                    await asyncio.sleep(delay)
        logger.info("Vocabulary enrichment sweep: %s", stats)
        return stats
    finally:
        if redis is not None:
            try:
                await redis.aclose()
            except Exception:  # noqa: BLE001
                pass
        await close_db()


@celery_app.task(name="app.tasks.vocabulary_enrichment.export_reference_corpus")
def export_reference_corpus() -> dict:
    """Write the reference corpus JSON to REFERENCE_CORPUS_DIR (private; never the repo checkout)."""
    target = (settings.REFERENCE_CORPUS_DIR or "").strip()
    if not target:
        logger.info("REFERENCE_CORPUS_DIR is not set, skipping reference corpus export")
        return {"status": "skipped"}
    return asyncio.run(_export(Path(target)))


async def _export(root: Path) -> dict:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            payload = await reference_content.fetch_reference(conn)
            await conn.rollback()
        files = reference_content.build_files(payload)
        counts = {table: len(rows) for table, rows in payload.items()}
        meta = {
            "format": reference_content.FILE_FORMAT,
            "generated_at": datetime.now(UTC).isoformat(),
            "counts": counts,
            "duplicates": reference_content.audit_duplicates(payload["vocabulary_items"]),
        }
        written = reference_content.publish_export(files, root, meta)
        logger.info("Reference corpus exported to %s: %s", root, counts)
        return {"status": "exported", "counts": counts, "entries": written}
    finally:
        await close_db()


@celery_app.task(name="app.tasks.vocabulary_enrichment.fetch_missing_audio")
def fetch_missing_audio() -> dict:
    """Bounded backfill, including new words added outside quick-save."""
    if not settings.VOCAB_AUDIO_ENABLED:
        return {"status": "disabled"}
    return asyncio.run(_audio_batch())


async def _audio_batch() -> dict:
    from redis.asyncio import Redis
    from sqlalchemy import or_, select

    from app.models.vocabulary import VocabularyItem as Item
    from app.services.vocabulary_audio import lookup, save_media

    redis = Redis.from_url(settings.REDIS_URL, password=settings.REDIS_PASSWORD, decode_responses=True)
    key = "vocab:audio:cursor"
    stats = {"checked": 0, "changed": 0}
    try:
        # A lease also caps duplicate beat deliveries. It expires before the next run.
        if not await redis.set("vocab:audio:lease", "1", nx=True, ex=290):
            return {"status": "busy"}
        cursor = await redis.get(key)
        query = select(Item.id, Item.word, Item.part_of_speech).where(
            or_(Item.audio_url.is_(None), Item.audio_url == "")
        ).order_by(Item.id).limit(10)
        if cursor:
            query = query.where(Item.id > uuid.UUID(cursor))
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(query)).all()
        if not rows:
            await redis.delete(key)
        async with httpx.AsyncClient() as client:
            for item_id, word, part in rows:
                if " " in word:
                    await redis.set(key, str(item_id))
                    continue
                try:
                    data = await lookup(client, word, part.value)
                except httpx.HTTPError:
                    logger.warning("Dictionary unavailable, deferring audio batch")
                    await redis.set(key, str(item_id))
                    break
                if data:
                    async with AsyncSessionLocal() as db:
                        stats["changed"] += int(await save_media(db, item_id, word, part.value, data))
                stats["checked"] += 1
                await redis.set(key, str(item_id))
                await asyncio.sleep(1)
        return stats
    finally:
        await redis.aclose()
        await close_db()
