"""Streak routes beside an XP award, on a real Postgres: SQLite ignores FOR UPDATE.

An award holds the user row and then wants the streak row. A streak route that takes them the
other way round and writes a row referencing the user would deadlock with it.
"""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.entitlement import UserEntitlement
from app.models.learner_state import LearnerObservationEvent
from app.models.progress import DailyActivity, Streak
from app.models.user import User
from app.routes.learner_state import _credit_chat_streak
from app.routes.progress import claim_daily_reward, restore_streak, use_streak_freeze
from app.services.streak_service import CHAT_TURNS_FOR_STREAK
from app.services.xp_service import lock_reward_user


async def _wait_until_blocked(db: AsyncSession, task: asyncio.Task) -> None:
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    for _ in range(200):
        if await db.scalar(waiting):
            return
        assert not task.done(), f"did not wait for the user lock: {task}"
        await asyncio.sleep(0.02)
    raise AssertionError("the streak path never reached a lock")


def _chat_turn(user_id: uuid.UUID) -> LearnerObservationEvent:
    return LearnerObservationEvent(
        event_id=uuid.uuid4().hex, user_id=user_id, concept_id="grammar:articles", outcome="correct",
        confidence=0.5, observed_at=datetime.now(UTC), payload={"skill": "speaking"}, source="chat",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["freeze", "restore", "daily_reward", "chat"])
async def test_a_streak_path_waits_for_an_award_instead_of_deadlocking(db_engine, test_user, path):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    user_id, today = test_user.id, date.today()
    days_ago = {"freeze": 2, "restore": 0, "daily_reward": 0, "chat": 1}[path]
    async with maker() as setup:
        setup.add(Streak(
            user_id=user_id, current_streak=3, longest_streak=9, previous_streak=8 if path == "restore" else 0,
            last_activity_date=today - timedelta(days=days_ago), freeze_count=0,
        ))
        # A premium learner's monthly freeze grant references the user.
        setup.add(UserEntitlement(
            user_id=user_id, entitlement_id="premium", status="active", source="revenuecat"
        ))
        if path == "daily_reward":
            setup.add(DailyActivity(user_id=user_id, activity_date=today, xp_earned=5))
        if path == "chat":
            setup.add_all(_chat_turn(user_id) for _ in range(CHAT_TURNS_FOR_STREAK))
        await setup.commit()

    async def run() -> None:
        async with maker() as db:
            if path == "chat":
                await _credit_chat_streak(db, {user_id})
                return
            route = {"freeze": use_streak_freeze, "restore": restore_streak, "daily_reward": claim_daily_reward}[path]
            await route(db=db, current_user=await db.get(User, user_id))

    async with maker() as award, maker() as watch:
        await lock_reward_user(award, await award.get(User, user_id))
        task = asyncio.create_task(run())
        try:
            await _wait_until_blocked(watch, task)
            await award.execute(select(Streak.id).where(Streak.user_id == user_id).with_for_update())
            await award.commit()
        finally:
            await asyncio.wait({task}, timeout=10)
        await task

    async with maker() as db:
        streak = (await db.execute(select(Streak).where(Streak.user_id == user_id))).scalar_one()
        assert streak.current_streak == {"freeze": 3, "restore": 9, "daily_reward": 3, "chat": 4}[path]
        assert streak.last_activity_date == today
        assert (streak.last_reward_claim_date == today) is (path == "daily_reward")
