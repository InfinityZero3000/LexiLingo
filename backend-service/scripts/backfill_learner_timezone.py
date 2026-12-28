"""
Give learners who chose a reminder zone that zone as their learner day
======================================================================
`users.timezone` is the one zone since learner days (app/core/learner_time.py). A learner
who set a reminder zone before that has it only on `user_reminder_preferences`; this copies
it over for those with no `users.timezone` yet and a zone other than the default.

Before CUTOVER it only sets `users.timezone`: the switch then happens at the cutover like
everyone else's. After it, each change goes through `set_learner_timezone`, so no learner
day runs backwards (a westward zone waits for its midnight).

Run:
    cd backend-service
    venv/bin/python3 scripts/backfill_learner_timezone.py            # report only
    venv/bin/python3 scripts/backfill_learner_timezone.py --write    # apply (prod: owner confirms first)
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import column, select

from app.core.database import AsyncSessionLocal
from app.core.learner_time import CUTOVER, default_zone_name, set_learner_timezone, utcnow, validate_zone
from app.models.reminder import UserReminderPreference
from app.models.user import User


# The model no longer names it; the column stays until a contract migration drops it.
OLD_ZONE = column("timezone", _selectable=UserReminderPreference.__table__)


async def backfill(write: bool) -> Counter:
    zones: Counter = Counter()
    now = utcnow()
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(User, OLD_ZONE)
                .join(UserReminderPreference, UserReminderPreference.user_id == User.id)
                .where(User.timezone.is_(None))
                .order_by(User.id)
                .with_for_update(of=User)
            )
        ).all()
        for user, zone in rows:
            try:
                zone = validate_zone(zone)
            except ValueError:
                continue
            if zone == default_zone_name():
                continue
            zones[zone] += 1
            if not write:
                continue
            if now < CUTOVER and user.timezone_effective_at is None:
                user.timezone = zone
            else:
                await set_learner_timezone(db, user, zone, now, bypass_cooldown=True)
        if write:
            await db.commit()
    return zones


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--write", action="store_true", help="apply the zones")
    args = parser.parse_args()
    zones = asyncio.run(backfill(args.write))
    if not zones:
        print("No learner has a reminder zone to copy.")
    for zone, count in zones.most_common():
        print(f"{zone:<32} {count}")
    print("written" if args.write else "report only (pass --write to apply)")


if __name__ == "__main__":
    main()
