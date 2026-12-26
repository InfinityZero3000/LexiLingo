"""Weekly settlement: ranks, who is paid, and that a week is paid once."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models.gamification import LeaderboardEntry, UserWallet
from app.models.games import XPTransaction
from app.models.ranking_agent import RankingAgentJob
from app.models.rbac import Role
from app.models.reward_grant import UserRewardGrant
from app.models.user import User
from app.services import league_settlement
from app.services.league_settlement import reward_key, settle_due_weeks
from app.core.weeks import week_start_of

pytestmark = pytest.mark.asyncio

NOW = datetime.now(UTC)
LAST_WEEK = week_start_of(NOW) - timedelta(days=7)


async def _member(db, xp, *, week=LAST_WEEK, cohort=1, league="bronze", days=2, **user_kw):
    name = f"m{uuid.uuid4().hex[:10]}"
    user = User(
        email=f"{name}@example.com", username=name, hashed_password="x",
        is_active=True, is_verified=True, **user_kw,
    )
    db.add(user)
    await db.flush()
    db.add(LeaderboardEntry(
        user_id=user.id, week_start=week, week_end=week + timedelta(days=7),
        league=league, cohort=cohort, xp_earned=xp,
    ))
    for day in range(days):
        db.add(XPTransaction(
            user_id=user.id, amount=10, base_amount=10, source="lesson",
            source_id=str(uuid.uuid4()), created_at=week + timedelta(days=day, hours=12),
        ))
    await db.flush()
    return user


async def _gems(db, user):
    return await db.scalar(select(UserWallet.gems).where(UserWallet.user_id == user.id)) or 0


@pytest.fixture(autouse=True)
def _first_week(monkeypatch):
    monkeypatch.setattr(league_settlement, "FIRST_SETTLED_WEEK", LAST_WEEK)


async def test_pays_top_places_with_ties_and_skips_ineligible(db_session):
    test_role = Role(name="Test", slug="test", level=0)
    db_session.add(test_role)
    await db_session.flush()
    cheat = await _member(db_session, 900, role_id=test_role.id)
    winners = [await _member(db_session, xp) for xp in (500, 400, 400, 300, 200, 150)]
    one_day = await _member(db_session, 350, days=1)
    unverified = await _member(db_session, 360)
    unverified.is_verified = False
    await db_session.commit()

    (result,) = await settle_due_weeks(db_session, NOW)
    await db_session.commit()

    assert [await _gems(db_session, user) for user in winners] == [50, 30, 30, 10, 10, 10]
    for user in (cheat, one_day, unverified):
        assert await _gems(db_session, user) == 0
    ranks = dict((await db_session.execute(
        select(LeaderboardEntry.user_id, LeaderboardEntry.current_rank)
    )).all())
    # Everyone gets a place on the board; only the eligible are paid.
    assert ranks[cheat.id] == 1 and ranks[winners[1].id] == ranks[winners[2].id] == 3
    assert len(result["paid"]) == 6


async def test_a_week_settles_once(db_session):
    users = [await _member(db_session, 100 + i) for i in range(5)]
    await db_session.commit()

    await settle_due_weeks(db_session, NOW)
    await db_session.commit()
    assert await settle_due_weeks(db_session, NOW) == []
    await db_session.commit()

    grants = await db_session.scalar(
        select(func.count()).select_from(UserRewardGrant)
        .where(UserRewardGrant.reward_key == reward_key(LAST_WEEK))
    )
    assert grants == 5
    assert await _gems(db_session, users[-1]) == 50


async def test_small_cohorts_and_held_weeks_are_not_paid(db_session):
    small = [await _member(db_session, 300 + i, cohort=2) for i in range(2)]
    held = await _member(db_session, league_settlement.HELD_ABOVE_XP + 1)
    paid = [await _member(db_session, 200 + i) for i in range(3)]
    await db_session.commit()

    (result,) = await settle_due_weeks(db_session, NOW)
    await db_session.commit()

    assert [await _gems(db_session, user) for user in small] == [0, 0]
    assert await _gems(db_session, held) == 0
    assert result["held"] == [
        {"user_id": str(held.id), "league": "bronze", "cohort": 1,
         "xp": league_settlement.HELD_ABOVE_XP + 1}
    ]
    assert [await _gems(db_session, user) for user in paid] == [20, 30, 50]


async def test_catches_up_missed_weeks_but_never_the_current_one(db_session, monkeypatch):
    two_ago = LAST_WEEK - timedelta(days=7)
    monkeypatch.setattr(league_settlement, "FIRST_SETTLED_WEEK", two_ago)
    for week in (two_ago, LAST_WEEK, week_start_of(NOW)):
        for i in range(5):
            await _member(db_session, 150 + i, week=week)
    await db_session.commit()

    settled = await settle_due_weeks(db_session, NOW)
    await db_session.commit()

    assert [week["week_start"] for week in settled] == [
        two_ago.date().isoformat(), LAST_WEEK.date().isoformat()
    ]
    assert await db_session.scalar(
        select(func.count()).select_from(RankingAgentJob)
        .where(RankingAgentJob.job_type == "weekly_settlement")
    ) == 2


async def test_achievement_xp_is_not_a_day_of_practice(db_session):
    paid = [await _member(db_session, 200 + i) for i in range(5)]
    badge_only = await _member(db_session, 300, days=1)
    db_session.add(XPTransaction(
        user_id=badge_only.id, amount=50, base_amount=50, source="achievement",
        source_id=str(uuid.uuid4()), created_at=LAST_WEEK + timedelta(days=3),
    ))
    await db_session.commit()

    await settle_due_weeks(db_session, NOW)
    await db_session.commit()

    assert await _gems(db_session, badge_only) == 0
    assert await _gems(db_session, paid[-1]) == 50


async def test_a_week_waits_for_late_commits_before_settling(db_session):
    for i in range(5):
        await _member(db_session, 150 + i)
    await db_session.commit()
    this_monday = week_start_of(NOW)

    assert await settle_due_weeks(db_session, this_monday + timedelta(minutes=5)) == []
    settled = await settle_due_weeks(db_session, this_monday + timedelta(minutes=20))
    assert [week["week_start"] for week in settled] == [LAST_WEEK.date().isoformat()]
