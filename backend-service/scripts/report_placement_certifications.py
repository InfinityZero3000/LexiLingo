"""List learners whose certified level came only from a first placement. Read-only.

Until the placement paper stopped certifying, its first sitting set
users.certified_level outright. Those levels are kept (a level or rank is never
lowered); this report lets the owner decide later. A learner is listed when they
have an `initial` placement sitting, a certified level equal to what it scored,
and no level exam that certified (no `promotion` sitting with level_changed, no
`promotion` history row). User ids only, no emails.

    venv/bin/python -m scripts.report_placement_certifications [--json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from typing import Any

from sqlalchemy import and_, exists, select

from app.core.database import AsyncSessionLocal
from app.models.proficiency import (
    LevelAssessmentTest,
    UserLevelHistory,
    UserProficiencyProfile,
)
from app.models.user import User


async def find_placement_certified(session: Any) -> list[dict[str, Any]]:
    initial = LevelAssessmentTest.__table__.alias("initial_sitting")
    exam_certified = exists().where(
        LevelAssessmentTest.user_id == User.id,
        LevelAssessmentTest.test_type == "promotion",
        LevelAssessmentTest.level_changed.is_(True),
    )
    promotion_history = exists().where(
        and_(
            UserProficiencyProfile.user_id == User.id,
            UserLevelHistory.profile_id == UserProficiencyProfile.id,
            UserLevelHistory.change_type == "promotion",
        )
    )
    rows = await session.execute(
        select(User.id, User.certified_level, User.level)
        .join(initial, initial.c.user_id == User.id)
        .where(
            initial.c.test_type == "initial",
            User.certified_level.is_not(None),
            initial.c.assessed_level == User.certified_level,
            ~exam_certified,
            ~promotion_history,
        )
        .distinct()
        .order_by(User.id)
    )
    return [
        {"user_id": str(user_id), "certified_level": certified, "working_level": working}
        for user_id, certified, working in rows
    ]


async def main(as_json: bool) -> None:
    async with AsyncSessionLocal() as session:
        rows = await find_placement_certified(session)
    by_level = dict(sorted(Counter(r["certified_level"] for r in rows).items()))
    if as_json:
        print(json.dumps({"total": len(rows), "by_level": by_level, "users": rows}, indent=2))
        return
    print(f"{len(rows)} learner(s) certified by placement only: {by_level}")
    for row in rows:
        print(f"  {row['user_id']}: certified={row['certified_level']} working={row['working_level']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    asyncio.run(main(parser.parse_args().json))
