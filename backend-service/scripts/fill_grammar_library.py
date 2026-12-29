"""
Put the written grammar lessons in the library
==============================================
Adds the lessons of `content/grammar/lessons.json` as drafts and replaces the text of seeded
placeholders. A lesson somebody edited or published is left alone. With `--publish` the lessons
that still match the file are shown to learners; say in `--review` who read them, a person or not.

Run:
    cd backend-service
    venv/bin/python3 scripts/fill_grammar_library.py            # report only
    venv/bin/python3 scripts/fill_grammar_library.py --write    # apply (prod: owner confirms first)
    venv/bin/python3 scripts/fill_grammar_library.py --publish --review "who read them" --write
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.database import AsyncSessionLocal
from app.services.grammar_library import fill_drafts, publish_reviewed


async def run(write: bool, review: str | None = None) -> dict[str, list[str]]:
    async with AsyncSessionLocal() as db:
        done = await fill_drafts(db)
        if review:
            done["published"] = await publish_reviewed(db, review)
        await (db.commit() if write else db.rollback())
        return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--write", action="store_true", help="apply the changes")
    parser.add_argument("--publish", action="store_true", help="show the lessons to learners")
    parser.add_argument("--review", help="who read the lessons; kept in the audit log")
    args = parser.parse_args()
    if args.publish != bool((args.review or "").strip()):
        parser.error("--publish and --review go together")
    for change, names in asyncio.run(run(args.write, args.review)).items():
        print(f"{change}: {len(names)}")
        for name in names:
            print(f"  {name}")
    print("written" if args.write else "report only (pass --write to apply)")


if __name__ == "__main__":
    main()
