"""Transactional XP mutation shared by API and game session completion."""

import uuid
import logging
from dataclasses import asdict, dataclass
from datetime import date
from typing import Awaitable, Callable

from fastapi import HTTPException, status
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstanceState

from app.models.games import XPTransaction
from app.models.progress import DailyActivity, Streak
from app.models.user import User
from app.core.cache import invalidate_cache, build_cache_key, delete_cached_many
from app.core.learner_time import LearnerClock, learner_clock, load_learner_clock
from app.core.weeks import week_start_of
from app.services.level_service import (
    check_numeric_level_up,
    get_numeric_level_progress,
)
from app.services.rank_service import apply_rank_info_to_user, rank_for_user
from app.services.social_feed import publish_level_up


MAX_SINGLE_AWARD = 200
STREAK_MULTIPLIERS = {3: 1.2, 7: 1.5, 30: 2.0}
XP_SOURCE_CAPS = {
    "game": 100,
    "news": 15,
    "youtube": 15,
    "podcast": 20,
    "book": 25,
    "lesson": 50,
    "daily_challenge": 50,
}
# Paid exactly as advertised: no per-award ceiling and no streak bonus.
UNCAPPED_SOURCES: frozenset[str] = frozenset({"achievement"})
# The weekly league counts work, not rewards for it: base XP only, and nothing
# for achievements (no streak, item or achievement bonus decides a week).
NON_LEAGUE_SOURCES: frozenset[str] = frozenset({"achievement", "achievement_batch"})
# Sources where the same activity must never be awarded twice.
# source_id is required for these to enforce idempotency via the DB partial unique index.
REPEAT_SENSITIVE_SOURCES: frozenset[str] = frozenset(
    {"game", "lesson", "daily_challenge", "achievement"}
)
# Sources only the server may grant; /xp/award refuses them.
SERVER_ONLY_SOURCES: frozenset[str] = frozenset({"game", "achievement", "lesson", "daily_challenge"})


def challenge_source_id(challenge_id: str, day: date) -> str:
    """XP ledger key of a daily quest claim on a learner day. The `daily:` prefix keeps it
    apart from the UTC-day keys (`<id>:<date>`) written before learner days, so a date that
    now names a different span can never collide with one."""
    return f"daily:{challenge_id}:{day.isoformat()}"


@dataclass(frozen=True)
class XPAwardResult:
    xp_awarded: int
    base_xp: int
    multiplier: float
    new_total_xp: int
    daily_xp_today: int
    daily_cap_remaining: int | None
    leveled_up: bool
    old_level: int
    new_level: int
    current_xp_in_level: int
    level_progress_percent: float
    xp_for_next_level: int
    streak_days: int
    message: str
    streak_multiplier: float = 1.0
    item_multiplier: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)


async def get_daily_xp(user_id: uuid.UUID, db: AsyncSession) -> int:
    clock = await load_learner_clock(db, user_id)
    today_start, today_end = clock.bounds(clock.today)
    result = await db.execute(
        select(func.coalesce(func.sum(XPTransaction.amount), 0)).where(
            XPTransaction.user_id == user_id,
            XPTransaction.created_at >= today_start,
            XPTransaction.created_at < today_end,
            XPTransaction.source.not_in(UNCAPPED_SOURCES),
            XPTransaction.counts_toward_daily_cap.is_(True),
        )
    )
    return int(result.scalar() or 0)


async def get_daily_activity_xp(
    user_id: uuid.UUID, db: AsyncSession, day: date | None = None
) -> int:
    """XP earned in the learner's day from every source, as DailyActivity counts it.

    Differs from `get_daily_xp`, which counts only what the daily cap governs:
    server-computed lesson/challenge rewards keep their separate reward policy.
    """
    if day is None:
        day = (await load_learner_clock(db, user_id)).today
    result = await db.execute(
        select(DailyActivity.xp_earned).where(
            DailyActivity.user_id == user_id,
            DailyActivity.activity_date == day,
        )
    )
    return int(result.scalar() or 0)


def calculate_streak_multiplier(streak_days: int) -> float:
    for threshold, multiplier in sorted(
        STREAK_MULTIPLIERS.items(),
        reverse=True,
    ):
        if streak_days >= threshold:
            return multiplier
    return 1.0


def split_multiplier(stored: float, streak_days: int) -> tuple[float, float]:
    """Split a stored combined multiplier back into (streak, item) parts.

    The transaction keeps only the product. The streak part is read from the
    current streak, so one that has grown since cannot take more than the whole.
    """
    streak = min(calculate_streak_multiplier(streak_days), stored)
    return streak, round(stored / streak, 2) if streak > 0 else 1.0


async def get_streak_days(
    user_id: uuid.UUID, db: AsyncSession, clock: LearnerClock | None = None
) -> int:
    result = await db.execute(select(Streak).where(Streak.user_id == user_id))
    streak = result.scalar_one_or_none()
    if streak is None:
        return 0
    clock = clock or await load_learner_clock(db, user_id)
    return clock.streak_days(streak.current_streak, streak.last_activity_date)


# A client reports how long it spent, and nothing verifies it. One award is
# capped at an hour so a forged duration inflates the study-time stat by at
# most that, rather than by whatever number the caller felt like sending.
MAX_STUDY_MINUTES_PER_AWARD = 60


def capped_duration_seconds():
    """`duration_seconds` with the per-award ceiling applied, as SQL.

    A CASE rather than `least()`: that function does not exist in SQLite, which
    is what the tests run on, so it would have failed only in production.
    """
    from sqlalchemy import case

    ceiling = MAX_STUDY_MINUTES_PER_AWARD * 60
    return case(
        (XPTransaction.duration_seconds > ceiling, ceiling),
        else_=XPTransaction.duration_seconds,
    )


def _clamped_study_minutes(duration_seconds: int | None) -> int:
    if not duration_seconds or duration_seconds < 0:
        return 0
    return min(duration_seconds // 60, MAX_STUDY_MINUTES_PER_AWARD)


def _unsaved_fields(user: User) -> list[str]:
    state = inspect(user, raiseerr=False)
    if not isinstance(state, InstanceState) or not (state.persistent and state.modified):
        return []
    return sorted(attr.key for attr in state.attrs if attr.history.has_changes())


async def lock_reward_user(db: AsyncSession, user: User) -> User:
    """Serialize reward writers and refresh auth's potentially stale identity map.

    Call before staging changes to the user: sessions do not autoflush, so the
    re-read would silently drop them. Unsaved changes raise instead. Keep this
    lock until the caller's outer transaction commits; nested helpers must never
    commit it away.
    """
    if unsaved := _unsaved_fields(user):
        raise RuntimeError(f"lock_reward_user would drop unsaved user changes: {', '.join(unsaved)}")
    result = await db.execute(
        select(User).where(User.id == user.id).with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none() or user


async def invalidate_reward_caches(user_id: uuid.UUID | str | None = None) -> None:
    """Best-effort postcommit invalidation; None covers an admin batch."""
    from app.core.learner_view_cache import bump_learner_views

    try:
        await bump_learner_views(user_id)
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    namespaces = ("progress_me", "progress_xp", "progress_streak", "progress_weekly", "vocab_stats", "wallet", "challenges_daily")
    if user_id is None:
        # One learner's award does not clear boards: that scanned all of Redis on every award. A board
        # lives 30 s and is rebuilt at once for a learner whose own XP it does not show yet.
        for namespace in (*namespaces, "leaderboard"):
            try:
                await invalidate_cache(namespace)
            except Exception:
                logging.getLogger(__name__).warning("Reward cache invalidation failed: %s", namespace, exc_info=True)
    else:
        keys = [build_cache_key(namespace, user_id=str(user_id)) for namespace in namespaces]
        try:
            await delete_cached_many(keys)
        except Exception:
            logging.getLogger(__name__).warning("Reward cache invalidation failed", exc_info=True)


async def _active_xp_boost(db: AsyncSession, user_id: uuid.UUID) -> float:
    from app.services.item_effects_service import ItemEffectsService

    return await ItemEffectsService(db).get_xp_multiplier(user_id)


async def apply_xp_boost(
    db: AsyncSession, user_id: uuid.UUID, amount: int
) -> tuple[int, float]:
    """Scale XP a caller already calculated by an active Double XP boost.

    For the paths that stage their own amount through ``record_xp_reward``
    (lessons, vocabulary review). Returns the boosted amount and the
    multiplier, so the XPTransaction can record both.
    """
    if amount <= 0:
        return amount, 1.0
    multiplier = await _active_xp_boost(db, user_id)
    if multiplier <= 1.0:
        return amount, 1.0
    return int(round(amount * multiplier)), multiplier


async def record_xp_reward(
    *, db: AsyncSession, user: User, source: str, source_id: str,
    amount: int, source_detail: str | None = None,
    base_amount: int | None = None, multiplier: float = 1.0,
    duration_seconds: int | None = None, study_time_minutes: int = 0,
    lessons_completed: int = 0, vocabulary_reviewed: int = 0,
    counts_toward_daily_cap: bool = False,
    clock: LearnerClock | None = None,
) -> XPTransaction:
    """Stage an already calculated reward, without changing its reward policy.

    The user lock also makes this safe for standalone service callers. Routes
    acquire it before changing completion/SRS state. The caller owns commit.
    The award counts toward the learner's day and toward the UTC league week of now.
    """
    if amount < 0 or not source_id:
        raise ValueError("A reward requires nonnegative XP and a durable source_id")
    # Flush earlier rewards in this transaction before refreshing the identity
    # map (achievement evaluation can grant several rewards in one request).
    await db.flush()
    user = await lock_reward_user(db, user)
    existing = await db.scalar(select(XPTransaction.id).where(
        XPTransaction.user_id == user.id, XPTransaction.source == source,
        XPTransaction.source_id == source_id,
    ))
    if existing is not None:
        raise HTTPException(status_code=409, detail="XP already awarded for this activity.")
    clock = clock or learner_clock(user)
    now = clock.now
    old_xp = user.total_xp or 0
    new_xp = old_xp + amount
    leveled_up, old_level, new_level = check_numeric_level_up(old_xp, new_xp)
    user.total_xp = new_xp
    user.numeric_level = new_level
    rank_info = rank_for_user(user, numeric_level=new_level)
    apply_rank_info_to_user(user, rank_info)
    transaction = XPTransaction(
        user_id=user.id, amount=amount,
        base_amount=amount if base_amount is None else base_amount,
        multiplier=multiplier, source=source, source_id=source_id,
        counts_toward_daily_cap=counts_toward_daily_cap,
        source_detail=source_detail, duration_seconds=duration_seconds,
        level_before=old_level, level_after=new_level, leveled_up=leveled_up,
        learner_day=clock.today, created_at=now,
    )
    db.add(transaction)
    if leveled_up:
        publish_level_up(db, user.id, new_level)
    from app.services.streak_service import record_daily_activity
    await record_daily_activity(
        db, user.id, xp_earned=amount, lessons_completed=lessons_completed,
        vocabulary_reviewed=vocabulary_reviewed,
        study_time_minutes=study_time_minutes, league=rank_info.rank.value,
        league_xp=(
            0 if source in NON_LEAGUE_SOURCES
            else min(amount, amount if base_amount is None else base_amount)
        ),
        today=clock.today,
        week_start=week_start_of(now),
    )
    await db.flush()
    return transaction


async def award_xp_transaction(
    *,
    db: AsyncSession,
    user: User,
    source: str,
    base_xp: int,
    source_id: str | None = None,
    source_detail: str | None = None,
    duration_seconds: int | None = None,
    commit: bool = True,
    item_multiplier: float | None = None,
    streak_loader: Callable[
        [uuid.UUID, AsyncSession], Awaitable[int]
    ] = get_streak_days,
) -> XPAwardResult:
    uncapped = source in UNCAPPED_SOURCES
    if source not in XP_SOURCE_CAPS and not uncapped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported XP source: {source}",
        )
    if source in REPEAT_SENSITIVE_SOURCES and not source_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"source_id is required for source '{source}' to prevent duplicate awards.",
        )
    if base_xp < 0 or (base_xp > MAX_SINGLE_AWARD and not uncapped):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base XP amount.",
        )

    locked_user = await lock_reward_user(db, user)
    clock = learner_clock(locked_user)

    if source_id:
        existing = await db.execute(
            select(XPTransaction.id).where(
                XPTransaction.user_id == user.id,
                XPTransaction.source == source,
                XPTransaction.source_id == source_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="XP already awarded for this activity.",
            )

    streak_days = await (
        get_streak_days(user.id, db, clock)
        if streak_loader is get_streak_days
        else streak_loader(user.id, db)
    )
    streak_multiplier = 1.0
    item_boost = 1.0
    if uncapped:
        capped_base_xp = base_xp
        multiplier = 1.0
        xp_awarded = base_xp
    else:
        capped_base_xp = min(base_xp, XP_SOURCE_CAPS[source])
        if item_multiplier is None:
            # Double XP covers every capped source; callers that compute their
            # own (games combine it with Score Multiplier) pass it explicitly.
            # Nothing to scale at 0 XP, so no lookup either.
            item_multiplier = (
                await _active_xp_boost(db, user.id) if capped_base_xp > 0 else 1.0
            )
        streak_multiplier = calculate_streak_multiplier(streak_days)
        item_boost = max(1.0, item_multiplier)
        multiplier = streak_multiplier * item_boost
        xp_awarded = int(capped_base_xp * multiplier)

    old_xp = locked_user.total_xp or 0
    old_level = locked_user.numeric_level or 1
    if xp_awarded <= 0:
        progress = get_numeric_level_progress(old_xp)
        return XPAwardResult(
            xp_awarded=0,
            base_xp=capped_base_xp,
            multiplier=multiplier,
            streak_multiplier=streak_multiplier,
            item_multiplier=item_boost,
            new_total_xp=old_xp,
            daily_xp_today=await get_daily_activity_xp(user.id, db, clock.today),
            daily_cap_remaining=None,
            leveled_up=False,
            old_level=old_level,
            new_level=old_level,
            current_xp_in_level=progress.current_xp_in_level,
            level_progress_percent=progress.level_progress_percent,
            xp_for_next_level=progress.xp_for_next_level,
            streak_days=streak_days,
            message="No XP earned this time.",
        )

    new_xp = old_xp + xp_awarded
    leveled_up, calculated_old_level, new_level = check_numeric_level_up(
        old_xp,
        new_xp,
    )
    await record_xp_reward(
        db=db, user=locked_user, source=source,
        source_id=source_id or str(uuid.uuid4()), amount=xp_awarded,
        base_amount=capped_base_xp, multiplier=multiplier,
        source_detail=source_detail, duration_seconds=duration_seconds,
        counts_toward_daily_cap=not uncapped,
        study_time_minutes=_clamped_study_minutes(duration_seconds),
        clock=clock,
    )
    daily = await db.scalar(select(DailyActivity).where(
        DailyActivity.user_id == user.id,
        DailyActivity.activity_date == clock.today,
    ))
    if not uncapped:
        from app.services.streak_service import update_user_streak

        await update_user_streak(db, user.id, clock)

    if commit:
        try:
            await db.commit()
        except IntegrityError:
            # The pre-check above raced with a concurrent request for the same
            # (user_id, source, source_id) — the FOR UPDATE lock on `user`
            # normally serializes this, but the unique index is the real
            # guarantee. Surface it the same way the pre-check does instead
            # of a raw 500.
            await db.rollback()
            if source_id:
                existing = await db.execute(
                    select(XPTransaction.id).where(
                        XPTransaction.user_id == user.id,
                        XPTransaction.source == source,
                        XPTransaction.source_id == source_id,
                    )
                )
                if existing.scalar_one_or_none():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="XP already awarded for this activity.",
                    ) from None
            raise
        await invalidate_reward_caches(user.id)

    progress = get_numeric_level_progress(new_xp)
    message = f"+{xp_awarded} XP earned!"
    if leveled_up:
        message = f"Level up! You reached level {new_level}! +{xp_awarded} XP"

    return XPAwardResult(
        xp_awarded=xp_awarded,
        base_xp=capped_base_xp,
        multiplier=multiplier,
        streak_multiplier=streak_multiplier,
        item_multiplier=item_boost,
        new_total_xp=new_xp,
        daily_xp_today=daily.xp_earned,
        daily_cap_remaining=None,
        leveled_up=leveled_up,
        old_level=calculated_old_level,
        new_level=new_level,
        current_xp_in_level=progress.current_xp_in_level,
        level_progress_percent=progress.level_progress_percent,
        xp_for_next_level=progress.xp_for_next_level,
        streak_days=streak_days,
        message=message,
    )


async def get_existing_xp_award(
    *,
    db: AsyncSession,
    user: User,
    source: str,
    source_id: str,
) -> XPAwardResult | None:
    transaction_result = await db.execute(
        select(XPTransaction).where(
            XPTransaction.user_id == user.id,
            XPTransaction.source == source,
            XPTransaction.source_id == source_id,
        )
    )
    transaction = transaction_result.scalar_one_or_none()
    if transaction is None:
        return None

    user_result = await db.execute(select(User).where(User.id == user.id))
    current_user = user_result.scalar_one_or_none() or user
    total_xp = current_user.total_xp or 0
    progress = get_numeric_level_progress(total_xp)
    daily_xp_today = await get_daily_xp(user.id, db)
    streak_days = await get_streak_days(user.id, db, learner_clock(current_user))
    stored = transaction.multiplier or 1.0
    streak_multiplier, item_boost = split_multiplier(stored, streak_days)

    return XPAwardResult(
        xp_awarded=transaction.amount,
        base_xp=transaction.base_amount,
        multiplier=stored,
        streak_multiplier=streak_multiplier,
        item_multiplier=item_boost,
        new_total_xp=total_xp,
        daily_xp_today=daily_xp_today,
        daily_cap_remaining=None,
        leveled_up=bool(transaction.leveled_up),
        old_level=transaction.level_before or progress.numeric_level,
        new_level=transaction.level_after or progress.numeric_level,
        current_xp_in_level=progress.current_xp_in_level,
        level_progress_percent=progress.level_progress_percent,
        xp_for_next_level=progress.xp_for_next_level,
        streak_days=streak_days,
        message=f"+{transaction.amount} XP was already awarded.",
    )
