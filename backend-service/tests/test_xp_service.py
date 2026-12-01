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
async def test_award_locks_user_and_updates_weekly_leaderboard():
    user_id = uuid.uuid4()
    user = SimpleNamespace(
        id=user_id,
        total_xp=90,
        numeric_level=1,
        level="A1",
        rank="bronze",
        rank_score=0,
        rank_level_score=0,
        rank_proficiency_score=0,
    )
    daily = _make_daily(5)
    leaderboard = SimpleNamespace(xp_earned=20, league="bronze")
    db = MagicMock()
    # With source_id provided, there are 5 db.execute calls:
    # 1. SELECT ... FOR UPDATE (lock user row)
    # 2. SELECT XPTransaction (duplicate check — returns None = no duplicate)
    # 3. UPDATE users
    # 4. SELECT DailyActivity
    # 5. SELECT LeaderboardEntry ... FOR UPDATE
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one_or_none=user),
            _result(scalar_one_or_none=None),
            MagicMock(),
            _result(scalar_one_or_none=daily),
            _result(scalar_one_or_none=leaderboard),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    result = await award_xp_transaction(
        db=db,
        user=user,
        source="lesson",
        base_xp=10,
        source_id="lesson-uuid-001",
        daily_xp_loader=AsyncMock(return_value=5),
        streak_loader=AsyncMock(return_value=0),
        # The scripted db.execute order has no slot for the Double XP
        # lookup; boosts are covered by test_double_xp_everywhere.py.
        item_multiplier=1.0,
    )

    assert result.xp_awarded == 10
    assert user.total_xp == 100
    assert daily.xp_earned == 15
    assert leaderboard.xp_earned == 30
    assert leaderboard.league == user.rank
    assert db.execute.await_count == 5
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_award_creates_current_week_leaderboard_entry():
    user_id = uuid.uuid4()
    user = SimpleNamespace(
        id=user_id,
        total_xp=0,
        numeric_level=1,
        level="A1",
        rank="bronze",
        rank_score=0,
        rank_level_score=0,
        rank_proficiency_score=0,
    )
    db = MagicMock()
    # 5 execute calls: lock user, duplicate check (None), UPDATE users, daily (None), leaderboard (None)
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one_or_none=user),
            _result(scalar_one_or_none=None),
            MagicMock(),
            _result(scalar_one_or_none=None),
            _result(scalar_one_or_none=None),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    await award_xp_transaction(
        db=db,
        user=user,
        source="lesson",
        base_xp=10,
        source_id="lesson-uuid-002",
        daily_xp_loader=AsyncMock(return_value=0),
        streak_loader=AsyncMock(return_value=0),
        # The scripted db.execute order has no slot for the Double XP
        # lookup; boosts are covered by test_double_xp_everywhere.py.
        item_multiplier=1.0,
    )

    leaderboard_entries = [
        call.args[0]
        for call in db.add.call_args_list
        if call.args[0].__class__.__name__ == "LeaderboardEntry"
    ]
    assert len(leaderboard_entries) == 1
    assert leaderboard_entries[0].xp_earned == 10
    assert leaderboard_entries[0].league == user.rank


# ── Game XP must respect a purchased double_xp/triple_xp shop boost ──────────

@pytest.mark.asyncio
async def test_game_xp_award_applies_item_multiplier_on_top_of_streak():
    """A purchased Double XP boost (item_multiplier=2.0) must scale game XP,
    not just lesson/challenge XP — this was previously a dead purchase for
    players who only play the mini-games."""
    user_id = uuid.uuid4()
    user = _make_user(user_id)
    daily = _make_daily(0)
    leaderboard = SimpleNamespace(xp_earned=0, league="bronze")
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one_or_none=user),
            _result(scalar_one_or_none=None),
            MagicMock(),
            _result(scalar_one_or_none=daily),
            _result(scalar_one_or_none=leaderboard),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    result = await award_xp_transaction(
        db=db,
        user=user,
        source="game",
        base_xp=10,
        source_id="game-session-001",
        item_multiplier=2.0,
        daily_xp_loader=AsyncMock(return_value=0),
        streak_loader=AsyncMock(return_value=0),
    )

    assert result.multiplier == 2.0
    assert result.xp_awarded == 20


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
async def test_item_multiplier_below_one_does_not_reduce_xp():
    """A missing/invalid boost (item_multiplier < 1.0) must never penalize XP."""
    user_id = uuid.uuid4()
    user = _make_user(user_id)
    daily = _make_daily(0)
    leaderboard = SimpleNamespace(xp_earned=0, league="bronze")
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one_or_none=user),
            _result(scalar_one_or_none=None),
            MagicMock(),
            _result(scalar_one_or_none=daily),
            _result(scalar_one_or_none=leaderboard),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    result = await award_xp_transaction(
        db=db,
        user=user,
        source="game",
        base_xp=10,
        source_id="game-session-002",
        item_multiplier=0.0,
        daily_xp_loader=AsyncMock(return_value=0),
        streak_loader=AsyncMock(return_value=0),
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
async def test_non_repeat_sensitive_source_allows_missing_source_id() -> None:
    """Sources like 'news' do not require source_id."""
    user = _make_user()
    db = _make_db(
        _result(scalar_one_or_none=user),
        MagicMock(),
        _result(scalar_one_or_none=None),
        _result(scalar_one_or_none=None),
    )

    result = await award_xp_transaction(
        db=db,
        user=user,
        source="news",
        base_xp=10,
        source_id=None,
        daily_xp_loader=AsyncMock(return_value=0),
        streak_loader=AsyncMock(return_value=0),
        # The scripted db.execute order has no slot for the Double XP
        # lookup; boosts are covered by test_double_xp_everywhere.py.
        item_multiplier=1.0,
    )

    assert result.xp_awarded == 10


@pytest.mark.asyncio
async def test_repeat_sensitive_source_with_source_id_proceeds() -> None:
    """A repeat-sensitive source with source_id provided is accepted."""
    user = _make_user()
    # execute order: lock user, dup-check (None=no dup), UPDATE users, daily (None), leaderboard (None)
    db = _make_db(
        _result(scalar_one_or_none=user),
        _result(scalar_one_or_none=None),
        MagicMock(),
        _result(scalar_one_or_none=None),
        _result(scalar_one_or_none=None),
    )

    result = await award_xp_transaction(
        db=db,
        user=user,
        source="lesson",
        base_xp=10,
        source_id="lesson-uuid-003",
        daily_xp_loader=AsyncMock(return_value=0),
        streak_loader=AsyncMock(return_value=0),
        # The scripted db.execute order has no slot for the Double XP
        # lookup; boosts are covered by test_double_xp_everywhere.py.
        item_multiplier=1.0,
    )

    assert result.xp_awarded == 10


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
