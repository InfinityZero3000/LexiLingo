"""
Recompute every learner's rank under the CEFR-gated rule
========================================================
Ranks are recomputed lazily (on an XP award or a profile read), so learners who
have not been back since the rule changed still show their old tier. This
applies `rank_for_user` to everyone. It never lowers a rank: the old additive
formula's ranks are kept (owner decision 2026-12-22), so the report lists rises.

Run:
    cd backend-service
    venv/bin/python3 scripts/recompute_ranks.py            # report only
    venv/bin/python3 scripts/recompute_ranks.py --write    # apply (prod: owner confirms first)
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.user import User
from app.services.rank_service import apply_rank_info_to_user, rank_for_user


async def recompute(write: bool) -> Counter:
    moves: Counter = Counter()
    async with AsyncSessionLocal() as db:
        # Locked: an XP award committing a promotion mid-run must not be overwritten.
        users = (await db.scalars(select(User).order_by(User.id).with_for_update())).all()
        for user in users:
            info = rank_for_user(user)
            if info.rank.value != user.rank:
                moves[(user.rank, info.rank.value)] += 1
            if write:
                apply_rank_info_to_user(user, info)
        if write:
            await db.commit()
    return moves


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--write", action="store_true", help="apply the new ranks")
    args = parser.parse_args()
    moves = asyncio.run(recompute(args.write))
    if not moves:
        print("Every stored rank already matches.")
    for (before, after), count in sorted(moves.items()):
        print(f"{before:>9} -> {after:<9} {count}")
    print("written" if args.write else "report only (pass --write to apply)")


if __name__ == "__main__":
    main()
