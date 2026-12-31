"""
Put the written grammar lessons in the library
==============================================
Adds the lessons of `content/grammar/lessons.json` as drafts and replaces the text of seeded
placeholders. A lesson somebody edited or published is left alone. With `--publish` the lessons
that still match the file are shown to learners. With `--vietnamese` lessons without a Vietnamese
summary get the file's, published ones too. Say in `--review` who read the text, a person or not.

Run:
    cd backend-service
    venv/bin/python3 scripts/fill_grammar_library.py            # report only
    venv/bin/python3 scripts/fill_grammar_library.py --write    # apply (prod: owner confirms first)
    venv/bin/python3 scripts/fill_grammar_library.py --publish --review "who read them" --write
    venv/bin/python3 scripts/fill_grammar_library.py --vietnamese --review "who read them" --write
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.database import AsyncSessionLocal
from app.services.grammar_library import add_vietnamese, fill_drafts, publish_reviewed


async def run(write: bool, publish: bool, vietnamese: bool, review: str) -> dict[str, list[str]]:
    async with AsyncSessionLocal() as db:
        done = await fill_drafts(db)
        if vietnamese:
            done["vietnamese"] = await add_vietnamese(db, review)
        if publish:
            done["published"] = await publish_reviewed(db, review)
        await (db.commit() if write else db.rollback())
        return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--write", action="store_true", help="apply the changes")
    parser.add_argument("--publish", action="store_true", help="show the lessons to learners")
    parser.add_argument("--vietnamese", action="store_true", help="add the Vietnamese summaries")
    parser.add_argument("--review", default="", help="who read the text; kept in the audit log")
    args = parser.parse_args()
    if (args.publish or args.vietnamese) != bool(args.review.strip()):
        parser.error("--review goes with --publish or --vietnamese")
    for change, names in asyncio.run(run(args.write, args.publish, args.vietnamese, args.review)).items():
        print(f"{change}: {len(names)}")
        for name in names:
            print(f"  {name}")
    print("written" if args.write else "report only (pass --write to apply)")


if __name__ == "__main__":
    main()
