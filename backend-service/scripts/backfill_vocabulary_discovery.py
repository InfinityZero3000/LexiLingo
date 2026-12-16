"""Review an idempotent provenance/CEFR backfill; writes require explicit --apply.

python -m scripts.backfill_vocabulary_discovery > /tmp/vocabulary-provenance.json
python -m scripts.backfill_vocabulary_discovery --apply

Only Anki-source definitions with exact word/POS CEFR-J or Octanove matches
become trusted. A user-created word is never trusted because of a label match.
No rows, saved collections or review schedules are deleted or re-enrolled.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from app.models.vocabulary import VocabularyItem
from app.services.vocabulary_provenance import load_cefr_labels, provenance_values

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "ai-service/data/corpora/cefr_profiles"


async def backfill(db, labels: dict, *, apply: bool = False) -> dict:
    rows = await db.stream_scalars(
        select(VocabularyItem).order_by(VocabularyItem.id).execution_options(yield_per=500)
    )
    scanned = 0
    changes = []
    distribution = Counter()
    async for item in rows:
        scanned += 1
        values = provenance_values(item, labels)
        changed = {key: value for key, value in values.items() if getattr(item, key) != value}
        if changed:
            changes.append({"id": str(item.id), "word": item.word, "changes": changed})
        status = values.get("content_status", item.content_status)
        level = values.get(
            "difficulty_level", getattr(item.difficulty_level, "value", item.difficulty_level)
        )
        distribution[f"{status}:{level}"] += 1
        if apply:
            for key, value in changed.items():
                setattr(item, key, value)
            if scanned % 500 == 0:
                await db.flush()
    if apply:
        await db.commit()
    return {
        "dry_run": not apply,
        "scanned": scanned,
        "changed": len(changes),
        "distribution": dict(distribution),
        "changes": changes,
    }


async def main(args):
    from app.core.database import AsyncSessionLocal

    labels = load_cefr_labels(args.cefr_j, args.octanove)
    async with AsyncSessionLocal() as db:
        print(
            json.dumps(await backfill(db, labels, apply=args.apply), ensure_ascii=False, indent=2)
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Apply reviewed metadata changes; default is dry-run"
    )
    parser.add_argument(
        "--cefr-j", type=Path, default=PROFILES / "cefrj-vocabulary-profile-1.5.csv"
    )
    parser.add_argument(
        "--octanove", type=Path, default=PROFILES / "octanove-vocabulary-profile-c1c2-1.0.csv"
    )
    asyncio.run(main(parser.parse_args()))
