"""Preview or import a checkout's dictionary. See docs/vocabulary-live.md."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path

import httpx
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal, close_db
from app.crud.vocabulary import vocabulary_crud
from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem
from app.services.vocabulary_audio import fill_media, lookup
from app.services.vocabulary_translation import (
    LOCALES,
    enrich_item,
    groq_keys,
    merge_result,
    real_definition,
)
from scripts.vocabulary_sources import iter_words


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
    if not eligible(row):
        return "skipped", None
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
    new = item is None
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
        # End the row lock and keep a different sense out of --translate.
        await db.commit()
        return "conflict", None
    known = {
        "gloss": row,
        "definition_translation": row.get("definitions") or {},
        "example": (row.get("examples") or [""])[0],
    }
    _, tr = merge_result(item.definition, item.translation, known, False, word)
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
            _, glosses = merge_result(row["definition"], {}, {"gloss": row}, False, row["word"])
            stats["eligible"] += 1
            if all(glosses.get(k) for k in LOCALES):
                stats["seven_languages"] += 1
            if args.apply:
                async with AsyncSessionLocal() as db:
                    status, item_id = await upsert(db, row)
                    stats[status] += 1
                if args.translate and item_id:
                    async with AsyncSessionLocal() as db:
                        outcome = await enrich_item(db, item_id, client)
                        stats["translation_" + outcome.status] += 1
                    if outcome.status != "complete":
                        await asyncio.sleep(6)
    print(json.dumps(dict(stats), indent=2))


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
