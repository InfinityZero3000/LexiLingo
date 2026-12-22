"""Weekly league settlement: rank every cohort of a finished week and pay its top places.

A week settles once, after it ends (Monday 00:00 UTC). The record of that is a
completed `weekly_settlement` RankingAgentJob, which is also what admins audit.
Gems go through `UserRewardGrant` (`league_week:<monday>`), so a replay pays nothing.
Tiers never move here: a tier follows XP and the certified level (`rank_service`).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.real_users import SEED_EMAIL_DOMAINS
from app.crud.gamification import WalletCRUD
from app.crud.leaderboard import competition_ranks
from app.models.gamification import ActivityFeed, LeaderboardEntry
from app.models.games import XPTransaction
from app.models.ranking_agent import RankingAgentJob
from app.models.rbac import Role
from app.models.reward_grant import UserRewardGrant
from app.models.user import User
from app.services.streak_service import week_start_of
from app.services.xp_service import NON_LEAGUE_SOURCES

JOB_TYPE = "weekly_settlement"
FIRST_SETTLED_WEEK = datetime(2026, 12, 21, tzinfo=UTC)
PLACE_GEMS = {1: 50, 2: 30, 3: 20}
PAID_PLACES = 10
OTHER_PAID_GEMS = 10
MIN_PAID_COHORT = 5
MIN_WEEK_XP = 100
MIN_ACTIVE_DAYS = 2
# ponytail: a fixed line from 2026-12 prod data (best real week 1,118 base XP); a week
# above it is held for an admin, not paid. Move to a per-tier percentile once tiers
# have hundreds of entrants.
HELD_ABOVE_XP = 5000
# A week is settled this long after it ends, so an award still committing at
# Sunday midnight is on the board first.
SETTLE_GRACE = timedelta(minutes=15)


def gems_for_place(place: int) -> int:
    if place in PLACE_GEMS:
        return PLACE_GEMS[place]
    return OTHER_PAID_GEMS if place <= PAID_PLACES else 0


def reward_key(week_start: datetime) -> str:
    return f"league_week:{week_start.date().isoformat()}"


def _is_seed(email: str | None) -> bool:
    return (email or "").lower().endswith(tuple(f"@{d}" for d in SEED_EMAIL_DOMAINS))


async def settle_due_weeks(db: AsyncSession, now: datetime | None = None) -> list[dict]:
    """Settle every finished week since FIRST_SETTLED_WEEK that has no record yet. Caller commits."""
    current = week_start_of((now or datetime.now(UTC)) - SETTLE_GRACE)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('league_settlement'))"))
    done = {
        config.get("week_start")
        for config in await db.scalars(
            select(RankingAgentJob.config).where(RankingAgentJob.job_type == JOB_TYPE)
        )
        if isinstance(config, dict)
    }
    results = []
    week = FIRST_SETTLED_WEEK
    while week < current:
        if week.date().isoformat() not in done:
            results.append(await settle_week(db, week))
        week += timedelta(days=7)
    return results


async def settle_week(db: AsyncSession, week_start: datetime) -> dict:
    rows = (
        await db.execute(
            select(LeaderboardEntry, User, Role.slug)
            .join(User, User.id == LeaderboardEntry.user_id)
            .outerjoin(Role, Role.id == User.role_id)
            .where(LeaderboardEntry.week_start == week_start)
            .order_by(LeaderboardEntry.xp_earned.desc(), User.id)
        )
    ).all()
    # Days with league XP: an achievement granted on a second day is not practice.
    active_days = dict(
        (
            await db.execute(
                select(
                    XPTransaction.user_id,
                    func.count(func.distinct(func.date(XPTransaction.created_at))),
                )
                .where(
                    XPTransaction.created_at >= week_start,
                    XPTransaction.created_at < week_start + timedelta(days=7),
                    XPTransaction.source.not_in(NON_LEAGUE_SOURCES),
                    XPTransaction.base_amount > 0,
                )
                .group_by(XPTransaction.user_id)
            )
        ).all()
    )
    cohorts: dict[tuple[str, int | None], list] = defaultdict(list)
    for row in rows:
        cohorts[(row[0].league, row[0].cohort)].append(row)

    key = reward_key(week_start)
    paid: list[dict] = []
    held: list[dict] = []
    for (league, cohort), members in cohorts.items():
        for rank, (entry, _, _) in zip(
            competition_ranks([entry.xp_earned or 0 for entry, _, _ in members]), members
        ):
            entry.current_rank = rank
        eligible = []
        for entry, user, role_slug in members:
            xp = entry.xp_earned or 0
            if not (
                user.is_active
                and user.is_verified
                and role_slug != "test"
                and not _is_seed(user.email)
                and xp >= MIN_WEEK_XP
                and active_days.get(user.id, 0) >= MIN_ACTIVE_DAYS
            ):
                continue
            if xp > HELD_ABOVE_XP:
                held.append({"user_id": str(user.id), "league": league, "cohort": cohort, "xp": xp})
                continue
            eligible.append(entry)
        if len(eligible) < MIN_PAID_COHORT:
            continue
        for place, entry in zip(
            competition_ranks([entry.xp_earned or 0 for entry in eligible]), eligible
        ):
            gems = gems_for_place(place)
            if not gems:
                break
            if await _pay(db, entry, key, gems, place, week_start):
                paid.append(
                    {
                        "user_id": str(entry.user_id),
                        "league": league,
                        "cohort": cohort,
                        "place": place,
                        "gems": gems,
                    }
                )

    now = datetime.now(UTC)
    artifact = {
        "week_start": week_start.date().isoformat(),
        "cohorts": len(cohorts),
        "entries": len(rows),
        "paid": paid,
        "held": held,
    }
    db.add(
        RankingAgentJob(
            requested_by_id=None,
            job_type=JOB_TYPE,
            status="completed",
            config={"week_start": week_start.date().isoformat()},
            progress={"stage": "completed", "percent": 100, "counters": {}},
            artifact=artifact,
            created_entity_ids={"paid": len(paid), "held": len(held)},
            started_at=now,
            completed_at=now,
        )
    )
    await db.flush()
    return artifact


async def _pay(
    db: AsyncSession,
    entry: LeaderboardEntry,
    key: str,
    gems: int,
    place: int,
    week_start: datetime,
) -> bool:
    granted = await db.scalar(
        insert(UserRewardGrant)
        .values(id=uuid.uuid4(), user_id=entry.user_id, reward_key=key, gems_awarded=gems)
        .on_conflict_do_nothing(index_elements=["user_id", "reward_key"])
        .returning(UserRewardGrant.id)
    )
    if granted is None:
        return False
    await WalletCRUD.add_gems(
        db, entry.user_id, gems, source="league_week", description=key, commit=False
    )
    db.add(
        ActivityFeed(
            user_id=entry.user_id,
            activity_type="league_result",
            activity_data={
                "week_start": week_start.date().isoformat(),
                "league": entry.league,
                "place": place,
                "gems": gems,
            },
            message=f"Finished #{place} in the {entry.league.capitalize()} league (+{gems} gems).",
            is_public=True,
        )
    )
    return True
