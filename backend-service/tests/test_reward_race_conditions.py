"""Real concurrent-request race tests — audit items #1/#2.

Each test drives two independent AsyncSessions (separate DB connections,
NullPool) against the same row with asyncio.gather, so Postgres — not
Python — decides the interleaving. This is what the audit's "Gap" list
called for: a genuine two-requests-at-once test, not a sequential one.
"""

import asyncio
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.crud.gamification import LeaderboardCRUD, WalletCRUD
from app.models.gamification import ChallengeRewardClaim, LeaderboardEntry, WalletTransaction
from app.models.user import User


def _sessionmaker(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.mark.asyncio
async def test_concurrent_add_gems_has_no_lost_update(db_engine, test_user: User):
    """Two simultaneous gem grants for the same user must both land —
    the with_for_update() row lock is what audit item #1 asked for."""
    make_session = _sessionmaker(db_engine)

    # Pre-create the wallet so both branches race on add_gems' lock, not on
    # get_or_create_wallet's own race handling (that's a separate concern).
    async with make_session() as setup_session:
        await WalletCRUD.get_or_create_wallet(setup_session, test_user.id)

    async def grant(amount: int, source: str):
        async with make_session() as session:
            await WalletCRUD.add_gems(session, test_user.id, amount, source=source)

    await asyncio.gather(grant(30, "race_a"), grant(70, "race_b"))

    async with make_session() as verify_session:
        wallet = await WalletCRUD.get_or_create_wallet(verify_session, test_user.id)
        assert wallet.gems == 100
        assert wallet.total_gems_earned == 100

        tx_count = await verify_session.execute(
            select(func.count()).select_from(WalletTransaction).where(
                WalletTransaction.user_id == test_user.id
            )
        )
        assert tx_count.scalar() == 2


@pytest.mark.asyncio
async def test_concurrent_challenge_claim_only_one_wins(db_engine, test_user: User):
    """Two simultaneous claims of the same daily challenge must not both
    pay out — the unique index on (user_id, challenge_id, claim_date) is
    the real guard behind the route's pre-check (audit item #2)."""
    make_session = _sessionmaker(db_engine)
    claim_date = datetime.combine(date.today(), datetime.min.time()).replace(tzinfo=timezone.utc)

    async def try_claim() -> bool:
        async with make_session() as session:
            claim = ChallengeRewardClaim(
                user_id=test_user.id,
                challenge_id="complete_lessons",
                claim_date=claim_date,
                xp_reward=20,
                gems_reward=0,
            )
            try:
                async with session.begin_nested():
                    session.add(claim)
                    await session.flush()
                await session.commit()
                return True
            except IntegrityError:
                await session.rollback()
                return False

    results = await asyncio.gather(try_claim(), try_claim())

    assert sorted(results) == [False, True]

    async with make_session() as verify_session:
        count = await verify_session.execute(
            select(func.count()).select_from(ChallengeRewardClaim).where(
                ChallengeRewardClaim.user_id == test_user.id,
                ChallengeRewardClaim.challenge_id == "complete_lessons",
            )
        )
        assert count.scalar() == 1


@pytest.mark.asyncio
async def test_concurrent_first_xp_never_overfills_a_cohort(db_engine, monkeypatch):
    """Learners of one tier earning their first XP of the week at the same moment
    each get a seat, and no cohort takes more than COHORT_SIZE of them."""
    from app.services import streak_service

    monkeypatch.setattr(streak_service, "COHORT_SIZE", 2)
    make_session = _sessionmaker(db_engine)
    async with make_session() as setup:
        users = [
            User(email=f"seat{i}@example.com", username=f"seat{i}", hashed_password="x")
            for i in range(5)
        ]
        setup.add_all(users)
        await setup.commit()
        user_ids = [user.id for user in users]

    async def first_xp(user_id):
        async with make_session() as session:
            await streak_service.record_daily_activity(
                session, user_id, xp_earned=5, league="bronze", today=_utc_day()
            )
            await session.commit()

    await asyncio.gather(*(first_xp(user_id) for user_id in user_ids))

    async with make_session() as verify:
        week_start, _ = LeaderboardCRUD.get_current_week_range()
        sizes = dict(
            (
                await verify.execute(
                    select(LeaderboardEntry.cohort, func.count())
                    .where(LeaderboardEntry.week_start == week_start)
                    .group_by(LeaderboardEntry.cohort)
                )
            ).all()
        )
    assert sizes == {1: 2, 2: 2, 3: 1}


@pytest.mark.asyncio
async def test_a_first_award_does_not_lock_its_tier_until_it_commits(db_engine):
    """The rest of a request (achievements, streak, caches) used to run while the whole tier waited."""
    from app.services import streak_service

    if db_engine.dialect.name != "postgresql":
        pytest.skip("advisory locks are PostgreSQL's")
    make_session = _sessionmaker(db_engine)
    async with make_session() as setup:
        users = [User(email=f"wait{i}@example.com", username=f"wait{i}", hashed_password="x") for i in range(2)]
        setup.add_all(users)
        await setup.commit()
        slow_id, quick_id = (user.id for user in users)

    async with make_session() as slow, make_session() as quick:
        await streak_service.record_daily_activity(slow, slow_id, xp_earned=5, league="bronze", today=_utc_day())
        await slow.flush()
        async with slow.begin_nested():
            pass  # a savepoint is not the end of the transaction
        await streak_service.record_daily_activity(quick, quick_id, xp_earned=5, league="bronze", today=_utc_day())
        await asyncio.wait_for(quick.commit(), timeout=5)
        await slow.commit()

    async with make_session() as verify:
        seats = (await verify.scalars(select(LeaderboardEntry.cohort))).all()
    assert seats == [1, 1]


@pytest.mark.asyncio
async def test_a_rolled_back_award_takes_no_seat(db_engine):
    from app.services import streak_service

    async with _sessionmaker(db_engine)() as session:
        user = User(email="undo@example.com", username="undo", hashed_password="x")
        session.add(user)
        await session.commit()
        savepoint = await session.begin_nested()
        await streak_service.record_daily_activity(session, user.id, xp_earned=5, league="bronze", today=_utc_day())
        await session.flush()
        await savepoint.rollback()
        await session.commit()
        assert (await session.scalars(select(LeaderboardEntry))).all() == []



def _utc_day():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).date()
