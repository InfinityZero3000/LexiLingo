"""Gems for reaching milestone XP levels, claimed once each by the learner.

The grant row and the wallet entry commit or roll back together. GET never pays.
"""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.reward_grant import UserRewardGrant
from app.models.user import User
from app.services.level_service import total_xp_for_level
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


async def level_rewards_overview(db: AsyncSession, user: User) -> dict:
    current = user.numeric_level or 1
    claimed = await _claimed_levels(db, user.id)
    return {
        "numeric_level": current,
        "total_xp": user.total_xp or 0,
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
    if (user.numeric_level or 1) < level:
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
