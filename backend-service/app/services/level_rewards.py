"""Gems for reaching milestone XP levels, claimed once each by the learner.

The grant row and the wallet entry commit or roll back together. GET never pays.
"""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.gamification import Achievement, UserAchievement
from app.models.reward_grant import UserRewardGrant
from app.models.user import User
from app.schemas.gamification import AchievementResponse
from app.services.level_service import calculate_numeric_level, total_xp_for_level
from app.services.xp_service import invalidate_reward_caches, lock_reward_user

LEVEL_REWARDS: dict[int, int] = {
    2: 10, 3: 10, 4: 15, 5: 30, 7: 20, 10: 50,
    15: 60, 20: 100, 25: 100, 30: 150, 40: 200, 50: 300,
}


def _key(level: int) -> str:
    return f"level_reward:{level}"


async def _claimed_levels(db: AsyncSession, user_id: UUID) -> set[int]:
    keys = await db.scalars(
        select(UserRewardGrant.reward_key).where(
            UserRewardGrant.user_id == user_id,
            UserRewardGrant.reward_key.like("level_reward:%"),
        )
    )
    return {int(key.split(":", 1)[1]) for key in keys}


def _state(level: int, current: int, claimed: set[int]) -> str:
    if level in claimed:
        return "claimed"
    return "claimable" if level <= current else "locked"


async def _level_badges(db: AsyncSession, user_id: UUID) -> list[dict]:
    """Read the actual catalog and ownership; never grant rewards on GET.

    Hidden achievements remain secret until earned by this particular learner.
    """
    rows = await db.execute(
        select(Achievement, UserAchievement.id)
        .outerjoin(
            UserAchievement,
            and_(
                UserAchievement.achievement_id == Achievement.id,
                UserAchievement.user_id == user_id,
            ),
        )
        .where(
            Achievement.condition_type == "numeric_level",
            Achievement.condition_value >= 1,
            or_(Achievement.is_hidden.is_(False), UserAchievement.id.is_not(None)),
        )
        .order_by(Achievement.condition_value, Achievement.name)
    )
    return [
        {
            "achievement": AchievementResponse.model_validate(achievement).model_dump(mode="json"),
            "xp_required": total_xp_for_level(achievement.condition_value),
            "is_unlocked": unlocked_id is not None,
        }
        for achievement, unlocked_id in rows
    ]


async def level_rewards_overview(db: AsyncSession, user: User) -> dict:
    total_xp = user.total_xp or 0
    # XP, not a potentially stale cached numeric_level, determines eligibility.
    current = calculate_numeric_level(total_xp)
    claimed = await _claimed_levels(db, user.id)
    return {
        "numeric_level": current,
        "total_xp": total_xp,
        "level_badges": await _level_badges(db, user.id),
        "rewards": [
            {
                "level": level,
                "gems": gems,
                "xp_required": total_xp_for_level(level),
                "status": _state(level, current, claimed),
            }
            for level, gems in sorted(LEVEL_REWARDS.items())
        ],
    }


async def claim_level_reward(db: AsyncSession, user: User, level: int) -> dict:
    gems = LEVEL_REWARDS.get(level)
    if gems is None:
        raise HTTPException(404, "No reward at this level")
    user = await lock_reward_user(db, user)
    if (user.total_xp or 0) < total_xp_for_level(level):
        raise HTTPException(422, "Reach this level to claim its reward")
    grant_id = await db.scalar(
        insert(UserRewardGrant)
        .values(user_id=user.id, reward_key=_key(level), gems_awarded=gems)
        .on_conflict_do_nothing(index_elements=["user_id", "reward_key"])
        .returning(UserRewardGrant.id)
    )
    if grant_id is None:
        wallet = await WalletCRUD.get_or_create_wallet(db, user.id, commit=False)
        balance = wallet.gems
        await db.rollback()
        return {"level": level, "gems_awarded": 0, "already_claimed": True, "gems": balance}
    wallet, _ = await WalletCRUD.add_gems(
        db, user.id, gems, source="level_reward", description=_key(level), commit=False
    )
    balance = wallet.gems
    await db.commit()
    await invalidate_reward_caches(user.id)
    return {"level": level, "gems_awarded": gems, "already_claimed": False, "gems": balance}
