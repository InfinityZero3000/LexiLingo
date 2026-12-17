"""One grant for passing a unit and one for its optional word game.

Callers own the transaction and invalidate reward caches after committing.
The grant and wallet entry must always succeed or roll back together.
"""

from collections.abc import Iterable
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.course import Course, Lesson, Unit
from app.models.games import GameSession
from app.models.progress import LessonCompletion
from app.models.reward_grant import UserRewardGrant

UNIT_GEMS = 10
BONUS_GEMS = 5
ROUND_SIZE = 5
REQUIRED_CORRECT = 3


def _key(unit_id: UUID, *, bonus: bool = False) -> str:
    return f"unit_scramble:{unit_id}" if bonus else f"unit_complete:{unit_id}"


async def roadmap_rewards(
    db: AsyncSession, user_id: UUID, unit_ids: Iterable[UUID]
) -> dict[UUID, dict]:
    """One lookup for the whole course. GET never issues rewards."""
    keys = {uid: (_key(uid), _key(uid, bonus=True)) for uid in unit_ids}
    grants = dict(
        (
            await db.execute(
                select(UserRewardGrant.reward_key, UserRewardGrant.gems_awarded).where(
                    UserRewardGrant.user_id == user_id,
                    UserRewardGrant.reward_key.in_([key for pair in keys.values() for key in pair]),
                )
            )
        ).all()
    )
    return {
        uid: {
            "reward_gems": grants.get(base, UNIT_GEMS),
            "reward_claimed": base in grants,
            "bonus_gems": grants.get(bonus, BONUS_GEMS),
            "bonus_claimed": bonus in grants,
        }
        for uid, (base, bonus) in keys.items()
    }


async def _credit(db: AsyncSession, user_id: UUID, unit_id: UUID, *, bonus: bool) -> int:
    key = _key(unit_id, bonus=bonus)
    amount = BONUS_GEMS if bonus else UNIT_GEMS
    grant_id = await db.scalar(
        insert(UserRewardGrant)
        .values(user_id=user_id, reward_key=key, gems_awarded=amount)
        .on_conflict_do_nothing(index_elements=["user_id", "reward_key"])
        .returning(UserRewardGrant.id)
    )
    if grant_id is None:
        return 0
    await WalletCRUD.add_gems(
        db,
        user_id,
        amount,
        source="unit_scramble" if bonus else "unit_complete",
        description=key,
        commit=False,
    )
    return amount


async def reward_passed_unit(db: AsyncSession, user_id: UUID, lesson: Lesson) -> int:
    """Called after flushing a passing LessonCompletion, including a fresh replay."""
    if not lesson.unit_id or not lesson.exercise_count:
        return 0
    passed = (
        select(LessonCompletion.lesson_id)
        .where(
            LessonCompletion.user_id == user_id,
            LessonCompletion.lesson_id == Lesson.id,
            LessonCompletion.is_passed.is_(True),
        )
        .exists()
    )
    # Match the roadmap even when legacy exercise counters are stale. Test for
    # the first exercise in SQL so unfinished lessons never transfer their JSON.
    remaining = select(Lesson.id).where(
        Lesson.unit_id == lesson.unit_id,
        Lesson.content["exercises"][0].as_string().is_not(None),
        ~passed,
    )
    if await db.scalar(remaining.limit(1)):
        return 0
    return await _credit(db, user_id, lesson.unit_id, bonus=False)


async def _challenge(db: AsyncSession, user_id: UUID, unit_id: UUID):
    return (
        await db.execute(
            select(Course.level, UserRewardGrant.id)
            .select_from(Unit)
            .join(Course, Course.id == Unit.course_id)
            .outerjoin(
                UserRewardGrant,
                (UserRewardGrant.user_id == user_id)
                & (UserRewardGrant.reward_key == _key(unit_id)),
            )
            .where(Unit.id == unit_id, Course.is_published.is_(True))
        )
    ).one_or_none()


async def challenge_level(db: AsyncSession, user_id: UUID, unit_id: UUID) -> str:
    row = await _challenge(db, user_id, unit_id)
    if row is None:
        raise HTTPException(404, "Unit not found")
    if row.id is None:
        raise HTTPException(403, "Complete the unit to unlock this game")
    return row.level


async def reward_scramble(db: AsyncSession, session: GameSession) -> int:
    """Only server-graded correct answers count. Power-ups cannot replace them."""
    data = session.session_data or {}
    if (
        session.game_type != "word_scramble"
        or not data.get("unit_id")
        or data.get("practice_only")
        or session.total_questions != ROUND_SIZE
        or session.correct_answers < REQUIRED_CORRECT
    ):
        return 0
    uid = UUID(data["unit_id"])
    row = await _challenge(db, session.user_id, uid)
    if row is None or row.id is None:
        return 0
    return await _credit(db, session.user_id, uid, bonus=True)
