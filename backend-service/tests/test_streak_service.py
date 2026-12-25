from datetime import UTC, date, datetime, time
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.progress import DailyActivity, Streak
from app.core import learner_time
from app.services import streak_service
from app.services.streak_service import update_user_streak


def _result(value=None):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


@pytest.mark.asyncio
async def test_update_user_streak_uses_the_learner_day(monkeypatch, db_session, test_user):
    fixed_today = date(2026, 6, 26)
    monkeypatch.setattr(learner_time, "utcnow", lambda: datetime.combine(fixed_today, time(12), tzinfo=UTC))
    monkeypatch.setattr(streak_service, "check_achievements_for_user", AsyncMock(return_value=[]))
    monkeypatch.setattr(streak_service, "delete_cached", AsyncMock())

    streak, increased, saved, achievements = await update_user_streak(db_session, test_user.id)

    assert streak.last_activity_date == fixed_today
    assert streak.current_streak == 1
    assert streak.longest_streak == 1
    assert streak.total_days_active == 1
    assert increased is True
    assert saved is False
    assert achievements == []


@pytest.mark.asyncio
async def test_concurrent_first_requests_create_one_streak_row(db_engine):
    """The app opens Home and the bootstrap fan-out together: every first request of a new learner
    used to INSERT its own row and the loser died on ix_streaks_user_id (a 500 on /progress/streak)."""
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.models.user import User
    from app.services.streak_service import ensure_streak_row

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        user = User(email=f"race-{uuid4().hex[:8]}@example.com", username=f"race{uuid4().hex[:8]}", hashed_password="x")
        s.add(user)
        await s.commit()
        user_id = user.id

    async def first_request() -> None:
        async with factory() as s:
            await ensure_streak_row(s, user_id)
            await s.commit()

    await asyncio.gather(*(first_request() for _ in range(8)))

    async with factory() as s:
        rows = (await s.execute(select(Streak).where(Streak.user_id == user_id))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_concurrent_first_activity_counts_one_day(monkeypatch, db_engine):
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.models.user import User

    fixed_today = date(2026, 6, 26)
    monkeypatch.setattr(learner_time, "utcnow", lambda: datetime.combine(fixed_today, time(12), tzinfo=UTC))
    monkeypatch.setattr(streak_service, "check_achievements_for_user", AsyncMock(return_value=[]))
    monkeypatch.setattr(streak_service, "delete_cached", AsyncMock())

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        user = User(email=f"race-{uuid4().hex[:8]}@example.com", username=f"race{uuid4().hex[:8]}", hashed_password="x")
        s.add(user)
        await s.commit()
        user_id = user.id

    async def activity() -> None:
        async with factory() as s:
            await update_user_streak(s, user_id)
            await s.commit()

    await asyncio.gather(*(activity() for _ in range(4)))

    async with factory() as s:
        streak = (await s.execute(select(Streak).where(Streak.user_id == user_id))).scalar_one()
    assert (streak.current_streak, streak.total_days_active, streak.last_activity_date) == (1, 1, fixed_today)


@pytest.mark.asyncio
async def test_update_user_streak_reuses_pending_daily_activity(
    monkeypatch, db_session, test_user
):
    fixed_today = date(2026, 8, 30)
    monkeypatch.setattr(learner_time, "utcnow", lambda: datetime.combine(fixed_today, time(12), tzinfo=UTC))
    monkeypatch.setattr(
        streak_service,
        "check_achievements_for_user",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(streak_service, "delete_cached", AsyncMock())
    db_session.sync_session.autoflush = False
    pending_activity = DailyActivity(
        user_id=test_user.id,
        activity_date=fixed_today,
        vocabulary_reviewed=1,
    )
    db_session.add(pending_activity)

    await update_user_streak(db_session, test_user.id)

    activities = (
        await db_session.execute(
            select(DailyActivity).where(
                DailyActivity.user_id == test_user.id,
                DailyActivity.activity_date == fixed_today,
            )
        )
    ).scalars().all()
    assert activities == [pending_activity]
    assert activities[0].vocabulary_reviewed == 1
