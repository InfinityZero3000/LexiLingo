"""What Premium gives in lessons and streaks. Who is premium is decided by EntitlementService."""

from datetime import date
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.progress import Streak
from app.models.reward_grant import UserRewardGrant
from app.services.entitlement_service import EntitlementService

MONTHLY_STREAK_FREEZES = 2


async def has_unlimited_hearts(db: AsyncSession, user_id: UUID) -> bool:
    return await EntitlementService.is_active(db, user_id)


async def grant_monthly_freezes(db: AsyncSession, streak: Streak, today: date) -> bool:
    """Add this month's streak freezes once. The caller holds the streak row lock and commits.

    Lazy, on the learner's own day: whoever reads `freeze_count` to save a streak calls it first,
    so a freeze is there for the very day it is needed and no job has to walk every subscriber.
    """
    if not await EntitlementService.is_active(db, streak.user_id):
        return False
    granted = await db.scalar(
        insert(UserRewardGrant)
        .values(user_id=streak.user_id, reward_key=f"premium_freeze:{today:%Y-%m}", gems_awarded=0)
        .on_conflict_do_nothing(index_elements=["user_id", "reward_key"])
        .returning(UserRewardGrant.id)
    )
    if granted is None:
        return False
    streak.freeze_count = (streak.freeze_count or 0) + MONTHLY_STREAK_FREEZES
    return True
