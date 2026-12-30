import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from sqlalchemy import and_, event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.learner_time import LearnerClock, load_learner_clock
from app.core.weeks import week_start_of
from app.models.gamification import LeaderboardEntry
from app.models.progress import DEFAULT_DAILY_GOAL_XP, DailyActivity, Streak
from app.models.learner_state import LearnerObservationEvent
from app.core.cache import build_cache_key, delete_cached
from app.services import check_achievements_for_user
from app.services.premium_benefits import grant_monthly_freezes
from app.services.social_feed import publish_streak

logger = logging.getLogger(__name__)


async def ensure_streak_row(db: AsyncSession, user_id: UUID) -> None:
    """Create the learner's Streak row if it is missing, safe against concurrent first requests.

    The app opens Home and the bootstrap fan-out in parallel, so several first
    requests of a new learner can all see "no row". A plain INSERT lost the race on
    `ix_streaks_user_id`; ON CONFLICT DO NOTHING makes the loser a no-op.
    """
    if db.bind is not None and db.bind.dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    await db.execute(insert(Streak).values(user_id=user_id).on_conflict_do_nothing(index_elements=["user_id"]))


async def get_or_create_daily_activity(
    db: AsyncSession, user_id: UUID, today: date
) -> DailyActivity:
    """The DailyActivity row of the learner's day `today`, staged if it did not exist.

    Production sessions disable autoflush, so another service in the same
    request may already have staged today's row without making it visible to a
    SELECT — check `db.new` before querying, or two rows race for the same day.
    """
    staged = next(
        (
            row
            for row in db.new
            if isinstance(row, DailyActivity)
            and row.user_id == user_id
            and row.activity_date == today
        ),
        None,
    )
    if staged is not None:
        return staged

    result = await db.execute(
        select(DailyActivity).where(
            and_(
                DailyActivity.user_id == user_id,
                DailyActivity.activity_date == today,
            )
        ).with_for_update()
    )
    existing = result.scalar_one_or_none()
    if existing is not None:
        return existing

    created = DailyActivity(
        user_id=user_id,
        activity_date=today,
        xp_earned=0,
        lessons_completed=0,
        study_time_minutes=0,
        vocabulary_reviewed=0,
        # Set here, not by the column default: that applies at flush, and the
        # goal check below runs before it.
        daily_goal_xp=DEFAULT_DAILY_GOAL_XP,
    )
    db.add(created)
    return created


COHORT_SIZE = 30


def _open_cohort(session: Session, week_start: datetime, league: str) -> int:
    """The lowest cohort of this tier and week with a free seat, else a new one."""
    if session.get_bind().dialect.name == "postgresql":
        # Two first awards of one tier at once would both see the same free seat.
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"league:{week_start.date()}:{league}"},
        )
    sizes = dict(
        session.execute(
            select(LeaderboardEntry.cohort, func.count())
            .where(
                LeaderboardEntry.week_start == week_start,
                LeaderboardEntry.league == league,
                LeaderboardEntry.cohort.is_not(None),
            )
            .group_by(LeaderboardEntry.cohort)
        ).all()
    )
    return next(
        (cohort for cohort in sorted(sizes) if sizes[cohort] < COHORT_SIZE),
        max(sizes, default=0) + 1,
    )


async def open_cohort(db: AsyncSession, week_start: datetime, league: str) -> int:
    """A seat for a row the caller builds itself; the tier stays locked until its transaction ends."""
    return await db.run_sync(_open_cohort, week_start, league)


_UNSEATED = "unseated_league_entries"


@event.listens_for(Session, "before_commit")
def _seat_new_entries(session: Session) -> None:
    """Seat this week's newcomers as the last thing before the commit.

    The tier is locked until the transaction ends. Seating at the award held that lock through the
    rest of the request: on Monday morning 100 first awards queued behind each other for 8 seconds.
    """
    if session.in_nested_transaction() or _UNSEATED not in session.info:
        return
    entries = [entry for entry in session.info.pop(_UNSEATED) if entry in session]
    session.flush()
    for entry in sorted(entries, key=lambda row: (row.week_start, row.league)):
        entry.cohort = _open_cohort(session, entry.week_start, entry.league)
        session.flush([entry])


@event.listens_for(Session, "after_transaction_end")
def _forget_unseated(session: Session, transaction) -> None:
    if transaction.parent is None:
        session.info.pop(_UNSEATED, None)


async def record_weekly_leaderboard_activity(
    db: AsyncSession, user_id: UUID, xp: int, *, lessons: int = 0,
    league: str | None = None, week_start: datetime | None = None,
) -> None:
    """Add league XP and completed lessons to this week's entry. Never commits.

    A learner joins the week with their first XP: the entry takes `league`, the
    tier that award leaves them in, gets a seat in one of its cohorts when the
    transaction commits, and keeps both until the week ends, whatever tier they
    reach meanwhile.

    Callers must not commit on our behalf: lesson completion and challenge
    claims hold a row lock and finish their own transaction.
    """
    if xp <= 0 and lessons <= 0:
        return

    week_start = week_start or week_start_of(datetime.now(timezone.utc))
    entry = next(
        (
            row
            for row in db.new
            if isinstance(row, LeaderboardEntry)
            and row.user_id == user_id
            and row.week_start == week_start
        ),
        None,
    )
    if entry is None:
        await db.flush()
        entry = (
            await db.execute(
                select(LeaderboardEntry)
                .where(
                    LeaderboardEntry.user_id == user_id,
                    LeaderboardEntry.week_start == week_start,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
    if entry is not None:
        entry.xp_earned = (entry.xp_earned or 0) + xp
        entry.lessons_completed = (entry.lessons_completed or 0) + lessons
        return
    if xp <= 0:
        return

    entry = LeaderboardEntry(
        user_id=user_id,
        week_start=week_start,
        week_end=week_start + timedelta(days=7),
        league=league or "bronze",
        xp_earned=xp,
        lessons_completed=lessons,
    )
    db.add(entry)
    db.info.setdefault(_UNSEATED, []).append(entry)


async def record_daily_activity(
    db: AsyncSession,
    user_id: UUID,
    *,
    xp_earned: int = 0,
    lessons_completed: int = 0,
    study_time_minutes: int = 0,
    vocabulary_reviewed: int = 0,
    league: str | None = None,
    league_xp: int | None = None,
    today: date,
    week_start: datetime | None = None,
) -> DailyActivity:
    """Add a finished activity to today's totals and this week's leaderboard.

    Every counter is additive, so callers pass what just happened rather than a
    running total. `study_time_minutes` in particular was written only ever as
    0 by every creator of this row, which is why the progress page reported
    zero study time however much anyone practised — pass the real duration.

    The weekly leaderboard gets `league_xp` (default `xp_earned`): only 2 of the 8
    places that raised `User.total_xp` used to update it, so a learner who did
    lessons and vocabulary ranked below anyone who had played one game. Call this
    instead of touching either row by hand.

    `today` is the learner's day (`LearnerClock.today`); the league week is the UTC week
    of the award itself, never the week of that day: a Vietnamese learner's Monday starts
    on Sunday 17:00 UTC, which is still last week's league.
    """
    daily = await get_or_create_daily_activity(db, user_id, today)
    daily.xp_earned = (daily.xp_earned or 0) + xp_earned
    daily.lessons_completed = (daily.lessons_completed or 0) + lessons_completed
    daily.study_time_minutes = (daily.study_time_minutes or 0) + study_time_minutes
    daily.vocabulary_reviewed = (daily.vocabulary_reviewed or 0) + vocabulary_reviewed
    if daily.xp_earned >= (daily.daily_goal_xp or DEFAULT_DAILY_GOAL_XP):
        daily.daily_goal_met = True
    db.add(daily)
    await record_weekly_leaderboard_activity(
        db,
        user_id,
        xp_earned if league_xp is None else league_xp,
        lessons=lessons_completed,
        league=league,
        week_start=week_start or week_start_of(datetime.now(timezone.utc)),
    )
    return daily


CHAT_TURNS_FOR_STREAK = 3


async def chat_turns_today(db: AsyncSession, user_id: UUID, clock: LearnerClock | None = None) -> int:
    """Conversation turns delivered in the learner's day: observations that carry a skill payload.

    `event_id` is unique, so a redelivered turn is never counted twice. The scan is
    bounded by what one learner says in a day.
    """
    clock = clock or await load_learner_clock(db, user_id)
    start, end = clock.bounds(clock.today)
    payloads = (
        await db.execute(
            select(LearnerObservationEvent.payload).where(
                LearnerObservationEvent.user_id == user_id,
                LearnerObservationEvent.created_at >= start,
                LearnerObservationEvent.created_at < end,
            )
        )
    ).scalars()
    return sum(1 for payload in payloads if isinstance(payload, dict) and payload.get("skill"))


async def has_activity_today(db: AsyncSession, user_id: UUID, clock: LearnerClock | None = None) -> bool:
    """Whether today holds XP, a passed lesson, a vocabulary review or a real chat: what makes a day count.

    Chat pays no XP (more talk would mean more XP), so it counts through the turns
    the server scored itself, never through a client claim.
    """
    clock = clock or await load_learner_clock(db, user_id)
    daily = (
        await db.execute(
            select(DailyActivity).where(
                DailyActivity.user_id == user_id,
                DailyActivity.activity_date == clock.today,
            )
        )
    ).scalar_one_or_none()
    if daily is not None and bool(
        (daily.xp_earned or 0) > 0
        or (daily.lessons_completed or 0) > 0
        or (daily.vocabulary_reviewed or 0) > 0
    ):
        return True
    return await chat_turns_today(db, user_id, clock) >= CHAT_TURNS_FOR_STREAK


async def update_user_streak(
    db: AsyncSession, user_id: UUID, clock: LearnerClock | None = None
) -> tuple[Streak, bool, bool, list]:
    """
    Unified function to update user's streak.
    Handles:
    - Creating streak record if first time
    - Incrementing streak for consecutive days
    - Using streak freeze if available when a gap is 1 day
    - Resetting streak if gap > 1 day, saving current streak to previous_streak
    - Ensuring DailyActivity record exists
    - Checking streak-based achievements
    - Invalidating redis cache
    
    Returns:
    - (streak, streak_increased, streak_saved, unlocked_achievements)
    """
    result = await db.execute(
        select(Streak).where(Streak.user_id == user_id).with_for_update()
    )
    streak = result.scalar_one_or_none()
    
    clock = clock or await load_learner_clock(db, user_id)
    today = clock.today
    streak_increased = False
    streak_saved = False
    
    if not streak:
        await ensure_streak_row(db, user_id)
        result = await db.execute(select(Streak).where(Streak.user_id == user_id).with_for_update())
        streak = result.scalar_one()

    # A date written under an earlier zone is read on today's calendar (see as_day).
    last_date = clock.as_day(streak.last_activity_date)
    
    if last_date is None or last_date < today:
        await grant_monthly_freezes(db, streak, today)

    if last_date is not None and last_date >= today:
        # Already active today (a later date can only be one an earlier zone wrote), no change
        pass
    elif last_date == today - timedelta(days=1):
        # Consecutive day - increment streak
        streak.current_streak += 1
        streak.total_days_active += 1
        streak.last_activity_date = today
        streak_increased = True
        
        if streak.current_streak > streak.longest_streak:
            streak.longest_streak = streak.current_streak
    elif last_date and last_date < today - timedelta(days=1):
        # Gap in activity
        days_missed = (today - last_date).days - 1
        
        if getattr(streak, 'freeze_count', 0) > 0 and days_missed == 1:
            # Use freeze to save streak
            streak.freeze_count -= 1
            streak.current_streak += 1
            streak.total_days_active += 1
            streak.last_activity_date = today
            streak_saved = True
            streak_increased = True
            
            if streak.current_streak > streak.longest_streak:
                streak.longest_streak = streak.current_streak
        else:
            # Reset streak: save current streak to previous_streak before resetting
            streak.previous_streak = streak.current_streak
            streak.current_streak = 1
            streak.total_days_active += 1
            streak.last_activity_date = today
            streak_increased = True
    else:
        # First activity ever
        streak.current_streak = 1
        streak.total_days_active = 1
        streak.last_activity_date = today
        streak_increased = True
        
        if streak.current_streak > streak.longest_streak:
            streak.longest_streak = streak.current_streak
            
    # Ensure a DailyActivity record exists for today so weekly_activity is accurate
    if streak_increased:
        await get_or_create_daily_activity(db, user_id, today)
        publish_streak(db, user_id, streak.current_streak)

    await db.flush() # flush to DB before check_achievements
    
    # Check streak-based achievements
    unlocked_achievements = []
    try:
        # A day already counted moved nothing a streak badge reads.
        if streak_increased:
            unlocked_achievements = await check_achievements_for_user(db, user_id, "streak_update")
    except Exception as e:
        logger.error("Achievement check error: %s", e, exc_info=True)

    # Invalidate caches
    uid_str = str(user_id)
    await delete_cached(build_cache_key("progress_streak", user_id=uid_str))
    await delete_cached(build_cache_key("progress_weekly", user_id=uid_str))
    await delete_cached(build_cache_key("progress_me", user_id=uid_str))

    return streak, streak_increased, streak_saved, unlocked_achievements
