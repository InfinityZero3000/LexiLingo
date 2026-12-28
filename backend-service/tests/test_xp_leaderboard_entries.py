import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select

from app.crud.gamification import LeaderboardCRUD
from app.models.games import XPTransaction
from app.models.gamification import LeaderboardEntry
from app.models.user import User
from app.routes.xp import get_leaderboard
from app.services.xp_service import NON_LEAGUE_SOURCES, record_xp_reward


async def _user(db, name: str, total_xp: int = 0, active: bool = True) -> User:
    user = User(
        email=f"{name}.mail@example.com",
        username=name,
        hashed_password="x",
        display_name=name,
        is_active=active,
        is_verified=True,
        total_xp=total_xp,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _earn(db, user: User, source: str, amount: int) -> None:
    await record_xp_reward(
        db=db, user=user, source=source, source_id=str(uuid.uuid4()), amount=amount
    )
    await db.commit()


async def _ledger_ranking(db, week_start):
    """The week straight off the XP ledger: base XP, achievements excluded."""
    weekly = (
        select(XPTransaction.user_id, func.sum(XPTransaction.base_amount).label("wk"))
        .where(
            XPTransaction.created_at >= week_start,
            XPTransaction.source.not_in(NON_LEAGUE_SOURCES),
        )
        .group_by(XPTransaction.user_id)
        .subquery()
    )
    rows = await db.execute(
        select(User.id, weekly.c.wk)
        .join(weekly, User.id == weekly.c.user_id)
        .where(weekly.c.wk > 0)
        .order_by(weekly.c.wk.desc(), User.total_xp.desc().nullslast(), User.username)
    )
    return [(str(uid), int(wk)) for uid, wk in rows.all()]


@pytest.mark.asyncio
async def test_matches_ledger_ranking_across_sources(db_session, test_user):
    week_start, _ = LeaderboardCRUD.get_current_week_range()
    ann = await _user(db_session, "ann")
    bob = await _user(db_session, "bob")
    cat = await _user(db_session, "cat")
    await _earn(db_session, ann, "lesson", 40)
    await _earn(db_session, ann, "game", 25)
    await _earn(db_session, bob, "achievement", 200)  # not league XP: bob is not on the board
    await _earn(db_session, cat, "vocabulary_review", 10)
    await _earn(db_session, test_user, "lesson", 5)

    body = await get_leaderboard(limit=20, db=db_session, current_user=test_user)

    expected = await _ledger_ranking(db_session, week_start)
    assert [(e["user_id"], e["weekly_xp"]) for e in body["entries"]] == expected
    assert str(bob.id) not in {e["user_id"] for e in body["entries"]}
    assert [e["rank"] for e in body["entries"]] == [1, 2, 3]
    assert body["current_user"]["weekly_xp"] == 5
    assert body["current_user"]["rank"] == 3
    assert body["week_start"] == week_start.isoformat()


@pytest.mark.asyncio
async def test_caller_outside_top_n_gets_true_rank(db_session, test_user):
    for i, xp in enumerate([90, 80, 70, 60]):
        await _earn(db_session, await _user(db_session, f"u{i}"), "lesson", xp)
    await _earn(db_session, test_user, "lesson", 10)

    body = await get_leaderboard(limit=2, db=db_session, current_user=test_user)

    assert [e["weekly_xp"] for e in body["entries"]] == [90, 80]
    assert body["current_user"]["rank"] == 5
    assert body["current_user"]["weekly_xp"] == 10


@pytest.mark.asyncio
async def test_caller_without_xp_ranks_after_everyone_who_earned(db_session, test_user):
    await _earn(db_session, await _user(db_session, "a"), "lesson", 30)
    await _earn(db_session, await _user(db_session, "b"), "lesson", 20)

    body = await get_leaderboard(limit=20, db=db_session, current_user=test_user)

    assert body["current_user"]["weekly_xp"] == 0
    assert body["current_user"]["rank"] == 3


@pytest.mark.asyncio
async def test_ties_share_rank_and_break_on_total_xp_then_username(db_session, test_user):
    week_start, _ = LeaderboardCRUD.get_current_week_range()
    rich = await _user(db_session, "zed", total_xp=900)
    poor_b = await _user(db_session, "bea", total_xp=10)
    poor_a = await _user(db_session, "amy", total_xp=10)
    low = await _user(db_session, "low", total_xp=0)
    for u in (rich, poor_b, poor_a):
        await _earn(db_session, u, "lesson", 50)
    await _earn(db_session, low, "lesson", 20)
    # record_xp_reward raised total_xp; restore the fixture values the tie-break reads.
    for u, xp in ((rich, 900), (poor_b, 10), (poor_a, 10), (low, 0)):
        u.total_xp = xp
    await db_session.commit()

    body = await get_leaderboard(limit=20, db=db_session, current_user=test_user)

    assert [e["username"] for e in body["entries"]] == ["zed", "amy", "bea", "low"]
    assert [e["rank"] for e in body["entries"]] == [1, 1, 1, 4]
    assert [(e["user_id"], e["weekly_xp"]) for e in body["entries"]] == await _ledger_ranking(
        db_session, week_start
    )
    # A caller on the tied score is ranked with the group, as before.
    caller_tied = await get_leaderboard(limit=20, db=db_session, current_user=poor_a)
    assert caller_tied["current_user"]["rank"] == 1


@pytest.mark.asyncio
async def test_inactive_users_and_other_weeks_are_left_out(db_session, test_user):
    week_start, _ = LeaderboardCRUD.get_current_week_range()
    gone = await _user(db_session, "gone", active=False)
    await _earn(db_session, gone, "lesson", 500)
    last_week = await _user(db_session, "lastweek")
    db_session.add(
        LeaderboardEntry(
            user_id=last_week.id,
            week_start=week_start - timedelta(days=7),
            week_end=week_start,
            xp_earned=999,
        )
    )
    await db_session.commit()
    await _earn(db_session, test_user, "lesson", 15)

    body = await get_leaderboard(limit=20, db=db_session, current_user=test_user)

    assert [e["username"] for e in body["entries"]] == ["testuser"]
    assert body["current_user"]["rank"] == 1


class _Counter:
    def __init__(self, engine):
        self.engine, self.count, self.statements = engine.sync_engine, 0, []

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._hit)
        return self

    def __exit__(self, *_):
        event.remove(self.engine, "before_cursor_execute", self._hit)

    def _hit(self, _conn, _cursor, statement, *_):
        self.count += 1
        self.statements.append(statement)


@pytest.mark.asyncio
async def test_query_count_does_not_grow_with_users_or_xp_rows(db_session, test_user):
    async def measure() -> int:
        with _Counter(db_session.bind) as q:
            await get_leaderboard(limit=20, db=db_session, current_user=test_user)
        assert not [s for s in q.statements if "xp_transactions" in s]
        return q.count

    await _earn(db_session, test_user, "lesson", 5)
    small = await measure()

    for i in range(25):
        u = await _user(db_session, f"bulk{i}")
        for _ in range(3):
            await _earn(db_session, u, "game", 4)
    large = await measure()

    assert small == large == 3


@pytest.mark.asyncio
async def test_week_counts_base_xp_not_multipliers(db_session, test_user):
    await record_xp_reward(
        db=db_session, user=test_user, source="lesson", source_id=str(uuid.uuid4()),
        amount=30, base_amount=10, multiplier=3.0,
    )
    await db_session.commit()

    entry = await LeaderboardCRUD.get_entry(db_session, test_user.id)
    assert entry.xp_earned == 10
    await db_session.refresh(test_user)
    assert test_user.total_xp == 30
