"""
Put the written grammar lessons in the library as drafts
========================================================
Adds the lessons of `content/grammar/lessons.json` unpublished and replaces the text of
seeded placeholders. An admin reads each one and publishes it in Content Lab.

Run:
    cd backend-service
    venv/bin/python3 scripts/fill_grammar_library.py            # report only
    venv/bin/python3 scripts/fill_grammar_library.py --write    # apply (prod: owner confirms first)
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.database import AsyncSessionLocal
from app.services.grammar_library import fill_drafts


async def run(write: bool) -> dict[str, list[str]]:
    async with AsyncSessionLocal() as db:
        done = await fill_drafts(db)
        await (db.commit() if write else db.rollback())
        return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--write", action="store_true", help="apply the changes")
    args = parser.parse_args()
    for change, names in asyncio.run(run(args.write)).items():
        print(f"{change}: {len(names)}")
        for name in names:
            print(f"  {name}")
    print("written" if args.write else "report only (pass --write to apply)")


if __name__ == "__main__":
    main()
