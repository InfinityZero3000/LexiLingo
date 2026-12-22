"""List learners whose users.level disagrees with their profile's assessed level. Read-only.

Practice used to copy the profile's level over users.level on every batch, with no
history row and no learner-state epoch. It no longer writes it, so any old drift
stays until someone settles it through cefr_level_service.apply_level_change.

    venv/bin/python -m scripts.report_working_level_drift [--json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.proficiency import UserProficiencyProfile
from app.models.user import User


async def find_drift(session: Any) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(User.id, User.email, User.level, User.certified_level, UserProficiencyProfile.assessed_level)
        .join(UserProficiencyProfile, UserProficiencyProfile.user_id == User.id)
        .where(User.level.is_distinct_from(UserProficiencyProfile.assessed_level))
        .order_by(User.email)
    )
    return [
        {
            "user_id": str(user_id),
            "email": email,
            "users_level": level,
            "assessed_level": assessed,
            "certified_level": certified,
        }
        for user_id, email, level, certified, assessed in rows
    ]


async def main(as_json: bool) -> None:
    async with AsyncSessionLocal() as session:
        drift = await find_drift(session)
    if as_json:
        print(json.dumps(drift, indent=2))
        return
    print(f"{len(drift)} learner(s) with users.level != assessed_level")
    for row in drift:
        print(
            f"  {row['email']}: users.level={row['users_level']} "
            f"assessed={row['assessed_level']} certified={row['certified_level']}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    asyncio.run(main(parser.parse_args().json))
