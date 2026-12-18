import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.progress import DailyActivity
from app.services.xp_service import REPEAT_SENSITIVE_SOURCES, award_xp_transaction


@pytest.fixture(autouse=True)
def _streak_credit_is_tested_in_test_streak_from_xp():
    with patch("app.services.streak_service.update_user_streak", new=AsyncMock()):
        yield



def _result(*, scalar_one_or_none=None):
    result = MagicMock()
    result.scalar_one_or_none.return_value = scalar_one_or_none
    return result


def _make_daily(xp_earned: int) -> DailyActivity:
    """A real DailyActivity, not a namespace with only the fields in use.

    award_xp_transaction now routes this row through record_daily_activity,
    which touches every counter — a stand-in carrying just `xp_earned` is
    narrower than the real model and fails on the first new field.
    """
    return DailyActivity(
        user_id=uuid.uuid4(),
        activity_date=date.today(),
        xp_earned=xp_earned,
        lessons_completed=0,
        study_time_minutes=0,
        vocabulary_reviewed=0,
        daily_goal_xp=20,
    )


def _make_user(user_id: uuid.UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        total_xp=0,
        numeric_level=1,
        level="A1",
        rank="bronze",
        rank_score=0,
        rank_level_score=0,
        rank_proficiency_score=0,
    )


def _make_db(*side_effects) -> MagicMock:
    db = MagicMock()
    db.execute = AsyncMock(side_effect=list(side_effects))
    db.add = MagicMock()
    db.commit = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_award_locks_user_and_updates_weekly_leaderboard(db_session, test_user):
    from datetime import datetime, timedelta, timezone
    from app.models.gamification import LeaderboardEntry
    today = datetime.now(timezone.utc).date()
    monday = datetime.combine(today - timedelta(days=today.weekday()), datetime.min.time(), tzinfo=timezone.utc)
    test_user.total_xp = 90
    daily = DailyActivity(user_id=test_user.id, activity_date=today, xp_earned=5)
    board = LeaderboardEntry(user_id=test_user.id, week_start=monday, week_end=monday + timedelta(days=7), xp_earned=20, league='bronze')
    db_session.add_all([daily, board])
    await db_session.commit()

    result = await award_xp_transaction(db=db_session, user=test_user, source='lesson', base_xp=10, source_id='lesson-001')

    await db_session.refresh(test_user)
    await db_session.refresh(daily)
    await db_session.refresh(board)
    assert result.xp_awarded == 10
    assert test_user.total_xp == 100
    assert daily.xp_earned == 15
    assert board.xp_earned == 30
    assert board.league == test_user.rank


@pytest.mark.asyncio
async def test_award_creates_current_week_leaderboard_entry(db_session, test_user):
    from datetime import datetime, timedelta, timezone
    from app.models.gamification import LeaderboardEntry
    from sqlalchemy import select
    await award_xp_transaction(db=db_session, user=test_user, source='lesson', base_xp=10, source_id='lesson-002')
    entries = (await db_session.scalars(select(LeaderboardEntry).where(LeaderboardEntry.user_id == test_user.id))).all()
    assert len(entries) == 1
    today = datetime.now(timezone.utc).date()
    assert entries[0].week_start.date() == today - timedelta(days=today.weekday())
    assert entries[0].xp_earned == 10
    assert entries[0].league == test_user.rank


# ── Game XP must respect a purchased double_xp/triple_xp shop boost ──────────

@pytest.mark.asyncio
async def test_game_xp_award_applies_item_multiplier_on_top_of_streak(db_session, test_user):
    from datetime import datetime, timezone
    from app.models.progress import Streak
    db_session.add(Streak(user_id=test_user.id, current_streak=7, longest_streak=7, last_activity_date=datetime.now(timezone.utc).date()))
    await db_session.commit()
    result = await award_xp_transaction(
        db=db_session, user=test_user, source='game', base_xp=10,
        source_id='game-boost', item_multiplier=2.0,
    )
    assert result.multiplier == 3.0
    assert result.xp_awarded == 30
    assert (result.streak_multiplier, result.item_multiplier) == (1.5, 2.0)


@pytest.mark.parametrize(
    ("stored", "streak_days", "expected"),
    [
        (3.0, 7, (1.5, 2.0)),
        (2.0, 1, (1.0, 2.0)),
        (1.5, 7, (1.5, 1.0)),
        (1.0, 7, (1.0, 1.0)),
        (1.25, 30, (1.25, 1.0)),
    ],
)
def test_split_multiplier_recovers_streak_and_item_parts(stored, streak_days, expected):
    from app.services.xp_service import split_multiplier

    assert split_multiplier(stored, streak_days) == expected


@pytest.mark.asyncio
async def test_a_game_that_earns_nothing_does_not_claim_the_cap_was_reached():
    user = _make_user()
    db = _make_db(_result(scalar_one_or_none=user), _result(scalar_one_or_none=None))

    with patch("app.services.xp_service.get_daily_activity_xp", new_callable=AsyncMock, return_value=11):
        result = await award_xp_transaction(
            db=db,
            user=user,
            source="game",
            base_xp=0,
            source_id="game-session-nothing",
            daily_xp_loader=AsyncMock(return_value=11),
            streak_loader=AsyncMock(return_value=1),
        )

    assert (result.xp_awarded, result.daily_cap_remaining) == (0, 489)
    assert "cap" not in result.message.lower()


@pytest.mark.asyncio
async def test_item_multiplier_below_one_does_not_reduce_xp(db_session, test_user):
    result = await award_xp_transaction(
        db=db_session, user=test_user, source='game', base_xp=10,
        source_id='game-low-multiplier', item_multiplier=0.0,
    )
    assert result.multiplier == 1.0
    assert result.xp_awarded == 10


# ── Task 5: source_id requirement for repeat-sensitive sources ────────────────

@pytest.mark.parametrize("source", sorted(REPEAT_SENSITIVE_SOURCES))
@pytest.mark.asyncio
async def test_repeat_sensitive_source_requires_source_id(source: str) -> None:
    """award_xp_transaction raises 422 when source_id is absent for repeat-sensitive sources."""
    user = _make_user()
    db = _make_db()

    with pytest.raises(HTTPException) as exc_info:
        await award_xp_transaction(
            db=db,
            user=user,
            source=source,
            base_xp=10,
            source_id=None,
            daily_xp_loader=AsyncMock(return_value=0),
            streak_loader=AsyncMock(return_value=0),
        )

    assert exc_info.value.status_code == 422
    assert "source_id" in exc_info.value.detail
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_repeat_sensitive_source_allows_missing_source_id(db_session, test_user):
    from app.models.games import XPTransaction
    from sqlalchemy import select
    result = await award_xp_transaction(db=db_session, user=test_user, source='news', base_xp=10)
    transaction = (await db_session.scalars(select(XPTransaction).where(XPTransaction.user_id == test_user.id))).one()
    assert result.xp_awarded == transaction.amount == 10
    assert uuid.UUID(transaction.source_id)


@pytest.mark.asyncio
async def test_repeat_sensitive_source_with_source_id_proceeds(db_session, test_user):
    from app.models.games import XPTransaction
    from sqlalchemy import select
    result = await award_xp_transaction(db=db_session, user=test_user, source='lesson', base_xp=10, source_id='lesson-003')
    transaction = (await db_session.scalars(select(XPTransaction).where(XPTransaction.user_id == test_user.id))).one()
    assert result.xp_awarded == transaction.amount == 10
    assert transaction.source_id == 'lesson-003'


@pytest.mark.asyncio
async def test_daily_challenge_requires_source_id() -> None:
    """daily_challenge is repeat-sensitive and must provide source_id."""
    user = _make_user()
    db = _make_db()

    with pytest.raises(HTTPException) as exc_info:
        await award_xp_transaction(
            db=db,
            user=user,
            source="daily_challenge",
            base_xp=50,
            source_id=None,
            daily_xp_loader=AsyncMock(return_value=0),
            streak_loader=AsyncMock(return_value=0),
        )

    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_unsupported_source_raises_400() -> None:
    """An unknown source raises 400 before any source_id check."""
    user = _make_user()
    db = _make_db()

    with pytest.raises(HTTPException) as exc_info:
        await award_xp_transaction(
            db=db,
            user=user,
            source="cheat",
            base_xp=10,
            daily_xp_loader=AsyncMock(return_value=0),
            streak_loader=AsyncMock(return_value=0),
        )

    assert exc_info.value.status_code == 400
