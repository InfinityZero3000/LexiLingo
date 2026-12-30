"""
Progress Routes
API endpoints for tracking user progress

Following agent-skills/language-learning-patterns:
- progress-learning-streaks: Robust streak system with protections (3-5x engagement)
- gamification-achievement-badges: Meaningful achievements (25-40% engagement boost)
"""
from datetime import date, timedelta
import logging
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, and_, func, literal
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, release_read_transaction
from app.core.single_flight import coalesce_per_user
from app.core.dependencies import get_current_user
from app.core.cache import (
    build_cache_key,
    compute_cache_version,
    delete_cached,
    get_cached,
    set_cached,
)
from app.crud.progress import ProgressCRUD
from app.crud.course import CourseCRUD
from app.schemas.progress import (
    CourseProgressResponse,
    ProgressStatsResponse
)
from app.schemas.response import ApiResponse
from app.models.user import User
from app.models.progress import Streak, DailyActivity, LessonCompletion
from app.models.course import Lesson, Unit
from app.services.premium_benefits import grant_monthly_freezes
from app.services.streak_service import ensure_streak_row, has_activity_today, update_user_streak
from app.core.learner_time import LearnerClock, learner_clock
from app.services.xp_service import lock_reward_user
from app.services.request_facts import remember_streak
from app.crud.gamification import WalletCRUD

router = APIRouter(prefix="/progress", tags=["Progress"])
logger = logging.getLogger(__name__)


def _restores_used(streak: Streak, clock: LearnerClock) -> int:
    """Restores spent this month. Read-only: the stored counter resets inside a restore."""
    last = clock.as_day(streak.last_restore_date)
    today = clock.today
    if last is not None and (last.year, last.month) != (today.year, today.month):
        return 0
    return streak.restores_used_this_month or 0


def _can_restore(streak: Streak, clock: LearnerClock) -> bool:
    """Whether POST /streak/restore would accept: a live streak, shorter than the one it replaces."""
    current = clock.streak_days(streak.current_streak, streak.last_activity_date)
    return 0 < current <= (streak.previous_streak or 0) and _restores_used(streak, clock) < 3


def _active_today(streak: Streak | None, clock: LearnerClock) -> bool:
    return bool(streak and streak.last_activity_date and clock.as_day(streak.last_activity_date) == clock.today)


def _reward_available(streak: Streak, clock: LearnerClock, learned_today: bool = True) -> bool:
    return (
        _active_today(streak, clock)
        and learned_today
        and clock.as_day(streak.last_reward_claim_date) != clock.today
    )


def _day_fields(clock: LearnerClock) -> dict:
    return {"day": clock.today.isoformat(), "day_ends_at": clock.day_ends_at().isoformat()}


async def _activity_and_streak(
    db: AsyncSession, user_id: UUID, start: date, end: date
) -> tuple[list[DailyActivity], Streak | None]:
    anchor = select(literal(1)).subquery()
    rows = (await db.execute(
        select(DailyActivity, Streak)
        .select_from(anchor)
        .outerjoin(Streak, Streak.user_id == user_id)
        .outerjoin(
            DailyActivity,
            and_(
                DailyActivity.user_id == user_id,
                DailyActivity.activity_date >= start,
                DailyActivity.activity_date <= end,
            ),
        )
        .order_by(DailyActivity.activity_date)
    )).all()
    remember_streak(db, user_id, rows[0][1])
    return [activity for activity, _ in rows if activity is not None], rows[0][1]


@router.get("/me", response_model=ApiResponse[ProgressStatsResponse])
async def get_my_progress(
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get current user's overall progress statistics
    
    Returns:
    - Summary: Total XP, courses enrolled/completed, lessons completed
    - Recent activity: Last 7 days of activity
    - Course progress: Progress for all enrolled courses
    """
    uid = str(current_user.id)
    clock = learner_clock(current_user)
    today = clock.today
    cache_key = build_cache_key("progress_me", user_id=uid)
    # Keep the payload compatible with previous workers and rollback. The
    # day marker alone is never sufficient after a normal cache invalidation.
    cached_day = await get_cached(f"{cache_key}:day")
    cached = await get_cached(cache_key) if cached_day == today.isoformat() else None
    if cached is not None:
        response.headers["X-Cache-Version"] = compute_cache_version(cached)
        response.headers["X-Cache-Source"] = "redis"
        return ApiResponse(success=True, message="Progress retrieved successfully", data=cached)

    # Get user stats
    stats = await ProgressCRUD.get_user_stats(db, uid)
    
    # Get progress with course data in a single JOIN query (no N+1)
    rows = await ProgressCRUD.get_user_progress_with_courses(
        db, uid, limit=10
    )

    # Fetch accurate lessons_completed counts from lesson_completions in one query
    course_ids = [str(course.id) for _, course in rows]
    lesson_counts: dict[str, int] = {}
    if course_ids:
        lc_result = await db.execute(
            select(Unit.course_id, func.count(LessonCompletion.id).label("cnt"))
            .join(Lesson, Lesson.id == LessonCompletion.lesson_id)
            .join(Unit, Unit.id == Lesson.unit_id)
            .where(
                and_(
                    LessonCompletion.user_id == uid,
                    LessonCompletion.is_passed == True,
                    Unit.course_id.in_(course_ids),
                )
            )
            .group_by(Unit.course_id)
        )
        lesson_counts = {str(row.course_id): row.cnt for row in lc_result.all()}

    course_progress_list = []
    for progress, course in rows:
        course_progress_list.append({
            'course_id': str(course.id),
            'course_title': course.title,
            'progress_percentage': progress.progress_percentage,
            'lessons_completed': lesson_counts.get(str(course.id), 0),
            'total_lessons': course.total_lessons or 0,
            'total_xp_earned': progress.total_xp_earned,
            'started_at': progress.started_at,
            'last_activity_at': progress.last_activity_at,
        })
    
    seven_days_ago = today - timedelta(days=7)
    activity_rows = await db.execute(
        select(DailyActivity)
        .where(
            and_(
                DailyActivity.user_id == uid,
                DailyActivity.activity_date >= seven_days_ago,
            )
        )
        .order_by(DailyActivity.activity_date.desc())
    )
    recent_activity = [
        {
            "date": str(row.activity_date),
            "xp_earned": row.xp_earned,
            "lessons_completed": row.lessons_completed,
            "time_spent_minutes": row.study_time_minutes,
            "daily_goal_met": row.daily_goal_met,
        }
        for row in activity_rows.scalars().all()
    ]

    response_data = {
        'summary': stats,
        'recent_activity': recent_activity,
        'course_progress': course_progress_list
    }

    await release_read_transaction(db)
    await set_cached(cache_key, response_data, ttl=30)
    await set_cached(f"{cache_key}:day", today.isoformat(), ttl=30)
    response.headers["X-Cache-Version"] = compute_cache_version(response_data)
    response.headers["X-Cache-Source"] = "origin"

    return ApiResponse(
        success=True,
        message="Progress retrieved successfully",
        data=response_data
    )


@router.get("/courses/{course_id}", response_model=ApiResponse[CourseProgressResponse])
async def get_course_progress(
    course_id: str,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get detailed progress for a specific course
    
    Returns:
    - Course overview with progress percentage
    - Unit-by-unit progress breakdown
    - Lessons completed per unit
    """
    # Check if course exists
    course = await CourseCRUD.get_course(db, course_id)
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Course {course_id} not found"
        )
    
    # Check if user is enrolled
    is_enrolled = await CourseCRUD.is_user_enrolled(db, str(current_user.id), course_id)
    if not is_enrolled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not enrolled in this course"
        )
    
    # Get detailed progress
    progress_detail = await ProgressCRUD.get_course_progress_detail(
        db, str(current_user.id), course_id
    )
    
    if not progress_detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Progress not found for this course"
        )
    
    return ApiResponse(
        success=True,
        message="Course progress retrieved successfully",
        data=progress_detail
    )


# ============================================================================
# Weekly Progress Endpoints (Task 1.3)
# ============================================================================

@router.get("/weekly", response_model=ApiResponse[dict])
@coalesce_per_user("progress_weekly")
async def get_weekly_progress(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
) -> ApiResponse[dict]:
    """
    Get user's weekly progress for the last 7 days
    
    Returns:
    - days: List of daily activity data for last 7 days
    - total_xp: Total XP earned this week
    - average_xp: Average XP per day
    - best_day: Day with highest XP
    
    Used for weekly progress visualization in Flutter app.
    """
    clock = learner_clock(current_user)
    today = clock.today
    week_start = today - timedelta(days=6)  # Last 7 days including today
    cache_key = build_cache_key("progress_weekly", user_id=str(current_user.id))
    cached = await get_cached(cache_key)
    if isinstance(cached, dict) and cached.get("week_end") == today.isoformat():
        return ApiResponse(success=True, message="Weekly progress retrieved successfully", data=cached)

    activities, streak = await _activity_and_streak(
        db, current_user.id, week_start, today
    )

    # Aggregate weekly totals directly from DB records (missing days = 0)
    total_lessons = sum(a.lessons_completed for a in activities)
    total_study_time = sum(a.study_time_minutes for a in activities)
    goals_met_count = sum(1 for a in activities if a.daily_goal_met)

    # Create a map for quick lookup
    activity_map = {a.activity_date: a for a in activities}

    # Build response for each day of the week
    days = []
    day_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

    total_xp = 0
    best_day = None
    best_xp = 0
    
    for i in range(7):
        day_date = week_start + timedelta(days=i)
        activity = activity_map.get(day_date)
        
        xp = activity.xp_earned if activity else 0
        lessons = activity.lessons_completed if activity else 0
        minutes = activity.study_time_minutes if activity else 0
        goal_met = activity.daily_goal_met if activity else False
        
        total_xp += xp
        if xp > best_xp:
            best_xp = xp
            best_day = day_names[day_date.weekday()]
        
        days.append({
            'date': day_date.isoformat(),
            'day_name': day_names[day_date.weekday()],
            'xp_earned': xp,
            'lessons_completed': lessons,
            'study_time_minutes': minutes,
            'daily_goal_met': goal_met,
            'is_today': day_date == today,
        })
    
    # Calculate stats
    days_with_activity = len([d for d in days if d['xp_earned'] > 0])
    average_xp = round(total_xp / 7, 1) if total_xp > 0 else 0
    
    response_data = {
        'days': days,
        'total_xp': total_xp,
        'average_xp': average_xp,
        'best_day': best_day,
        'days_active': days_with_activity,
        'week_start': week_start.isoformat(),
        'week_end': today.isoformat(),
        'total_lessons': total_lessons,
        'total_study_time': total_study_time,
        'week_goal_progress': round(goals_met_count / 7, 2),
        'current_streak': clock.streak_days(streak.current_streak, streak.last_activity_date) if streak else 0,
        'longest_streak': streak.longest_streak if streak else 0,
    }
    
    await release_read_transaction(db)
    await set_cached(cache_key, response_data, ttl=30)
    return ApiResponse(
        success=True,
        message="Weekly progress retrieved successfully",
        data=response_data
    )


# ============================================================================
# Streak Endpoints
# ============================================================================

@router.get("/streak", response_model=ApiResponse[dict])
@coalesce_per_user("progress_streak")
async def get_my_streak(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
) -> ApiResponse[dict]:
    """
    Get current user's streak information
    
    Returns:
    - current_streak: Current consecutive days
    - longest_streak: Best streak ever achieved
    - total_days_active: Total days with learning activity
    - last_activity_date: Last date of learning activity
    - freeze_count: Available streak freezes
    - is_active_today: Whether user has learned today
    - streak_at_risk: Whether streak will be lost if no activity today
    """
    uid = str(current_user.id)
    clock = learner_clock(current_user)
    today = clock.today
    cache_key = build_cache_key("progress_streak", user_id=uid)
    # Keep the payload compatible with previous workers and rollback. The
    # day marker alone is never sufficient after a normal cache invalidation.
    cached_day = await get_cached(f"{cache_key}:day")
    cached = await get_cached(cache_key) if cached_day == today.isoformat() else None
    if cached is not None:
        if all(k in cached for k in ['previous_streak', 'restores_used_this_month', 'restores_remaining', 'can_restore', 'is_daily_reward_available', 'day_ends_at']):
            return ApiResponse(success=True, message="Streak retrieved successfully", data=cached)

    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    activities, streak = await _activity_and_streak(
        db, current_user.id, monday, sunday
    )

    if not streak:
        await ensure_streak_row(db, current_user.id)
        await db.commit()
        result = await db.execute(select(Streak).where(Streak.user_id == current_user.id))
        streak = result.scalar_one()
        remember_streak(db, current_user.id, streak)

    # Determine if active today and if streak is at risk
    is_active_today = _active_today(streak, clock)
    last_day = clock.as_day(streak.last_activity_date)

    # Streak is at risk if last activity was yesterday and no activity today
    streak_at_risk = bool(last_day and not is_active_today and last_day == today - timedelta(days=1))

    # Build weekly_activity: 7 booleans Mon–Sun for the current ISO week
    # today.weekday(): 0=Mon, 6=Sun
    weekly_activity = [False] * 7

    active_dates = {activity.activity_date for activity in activities}

    # A freeze covers today without a DailyActivity row: it keeps the streak, not the reward.
    learned_today = today in active_dates

    # Also count today as active if is_active_today (based on streak record)
    if is_active_today:
        active_dates.add(today)

    for i in range(7):
        day = monday + timedelta(days=i)
        weekly_activity[i] = day in active_dates

    response_data = {
        'current_streak': clock.streak_days(streak.current_streak, streak.last_activity_date),
        'longest_streak': streak.longest_streak,
        'total_days_active': streak.total_days_active,
        'last_activity_date': last_day.isoformat() if last_day else None,
        'freeze_count': streak.freeze_count,
        'is_active_today': is_active_today,
        'streak_at_risk': streak_at_risk and streak.current_streak > 0,
        'weekly_activity': weekly_activity,
        'previous_streak': streak.previous_streak if isinstance(streak.previous_streak, int) else 0,
        'restores_used_this_month': _restores_used(streak, clock),
        'restores_remaining': max(0, 3 - _restores_used(streak, clock)),
        'can_restore': _can_restore(streak, clock),
        'is_daily_reward_available': _reward_available(streak, clock, learned_today),
        **_day_fields(clock),
    }

    await release_read_transaction(db)
    await set_cached(cache_key, response_data, ttl=30)
    await set_cached(f"{cache_key}:day", today.isoformat(), ttl=30)

    return ApiResponse(
        success=True,
        message="Streak retrieved successfully",
        data=response_data
    )


@router.post("/streak/update", response_model=ApiResponse[dict])
async def update_streak(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Update user's streak after learning activity
    
    Called when user completes a lesson or review session.
    Automatically handles:
    - Creating streak if first time
    - Incrementing streak for consecutive days
    - Resetting streak if gap > 1 day
    - Using streak freeze if available
    - Updating longest streak
    
    Returns:
    - Updated streak information
    - streak_increased: Whether streak went up
    - streak_saved: Whether freeze was used
    """
    clock = learner_clock(current_user)
    if not await has_activity_today(db, current_user.id, clock):
        existing = (
            await db.execute(select(Streak).where(Streak.user_id == current_user.id))
        ).scalar_one_or_none()
        return ApiResponse(
            success=True,
            message="Streak unchanged: no activity today",
            data={
                "current_streak": clock.streak_days(existing.current_streak, existing.last_activity_date) if existing else 0,
                "longest_streak": existing.longest_streak if existing else 0,
                "total_days_active": existing.total_days_active if existing else 0,
                "freeze_count": existing.freeze_count if existing else 0,
                "streak_increased": False,
                "streak_saved": False,
                "achievements_unlocked": [],
                "last_activity_date": existing.last_activity_date.isoformat() if existing and existing.last_activity_date else None,
                "is_active_today": _active_today(existing, clock),
                **_day_fields(clock),
            },
        )

    # XP awards lock the user first; the same order here cannot deadlock with one.
    await lock_reward_user(db, current_user)
    streak, streak_increased, streak_saved, unlocked_achievements = await update_user_streak(db, current_user.id, clock)
    await db.commit()
    await db.refresh(streak)
    
    message = "Streak updated"
    if streak_saved:
        message = "Streak freeze used! Your streak is saved"
    elif streak_increased:
        message = f"{streak.current_streak} day streak!"
    
    response_data = {
        'current_streak': streak.current_streak,
        'longest_streak': streak.longest_streak,
        'total_days_active': streak.total_days_active,
        'freeze_count': streak.freeze_count,
        'streak_increased': streak_increased,
        'streak_saved': streak_saved,
        'achievements_unlocked': unlocked_achievements,
        'last_activity_date': streak.last_activity_date.isoformat() if streak.last_activity_date else None,
        'is_active_today': _active_today(streak, clock),
        'previous_streak': streak.previous_streak if isinstance(streak.previous_streak, int) else 0,
        'restores_used_this_month': _restores_used(streak, clock),
        'restores_remaining': max(0, 3 - _restores_used(streak, clock)),
        'can_restore': _can_restore(streak, clock),
        'is_daily_reward_available': _reward_available(streak, clock),
        **_day_fields(clock),
    }

    return ApiResponse(
        success=True,
        message=message,
        data=response_data
    )


@router.post("/streak/freeze", response_model=ApiResponse[dict])
async def use_streak_freeze(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Use a streak freeze to protect current streak
    
    Streak freezes prevent streak loss when missing a day.
    Can only be used if:
    - User has streak freezes available
    - The streak is alive or missed one day only (last activity yesterday or the day before)
    
    Returns:
    - Success/failure status
    - Remaining freeze count
    """
    # The user row first, like every XP award; the rows written below reference it.
    current_user = await lock_reward_user(db, current_user)
    result = await db.execute(
        select(Streak)
        .where(Streak.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    streak = result.scalar_one_or_none()
    
    if not streak:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No streak record found"
        )
    
    clock = learner_clock(current_user)
    today = clock.today
    await grant_monthly_freezes(db, streak, today)

    if streak.freeze_count <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No streak freezes available. Purchase from shop."
        )
    last_day = clock.as_day(streak.last_activity_date)

    # Check if freeze is needed
    if last_day is not None and last_day >= today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Streak is already active today, no freeze needed"
        )
    
    # One freeze covers one missed day, the same rule update_user_streak applies.
    if not (
        (streak.current_streak or 0) > 0
        and last_day
        and 1 <= (today - last_day).days <= 2
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This streak has already ended; a freeze covers one missed day only"
        )

    # Use the freeze
    streak.freeze_count -= 1
    streak.last_activity_date = today  # Mark as "covered" for today
    
    await db.commit()
    await db.refresh(streak)

    uid = str(current_user.id)
    await delete_cached(build_cache_key("progress_streak", user_id=uid))
    await delete_cached(build_cache_key("progress_weekly", user_id=uid))
    await delete_cached(build_cache_key("progress_me", user_id=uid))
    
    return ApiResponse(
        success=True,
        message=f"Streak freeze activated! {streak.freeze_count} freezes remaining",
        data={
            'current_streak': streak.current_streak,
            'freeze_count': streak.freeze_count,
            'freeze_used': True
        }
    )


@router.post("/streak/restore", response_model=ApiResponse[dict])
async def restore_streak(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Restore a broken streak using one of the 3 monthly restores
    """
    # The user row first, like every XP award; the rows written below reference it.
    current_user = await lock_reward_user(db, current_user)
    result = await db.execute(
        select(Streak)
        .where(Streak.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    streak = result.scalar_one_or_none()
    
    if not streak:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No streak record found to restore"
        )
        
    clock = learner_clock(current_user)
    today = clock.today

    streak.restores_used_this_month = _restores_used(streak, clock)

    if streak.restores_used_this_month >= 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already used your 3 streak restores for this month"
        )
        
    if streak.previous_streak <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No previous streak is available to restore"
        )
        
    current = clock.streak_days(streak.current_streak, streak.last_activity_date)
    if current == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Complete a learning activity first, then restore your streak"
        )

    if current > streak.previous_streak:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your current streak is already longer than the one to restore"
        )

    # Restore the streak: current_streak = previous_streak + 1
    old_streak = streak.previous_streak
    streak.current_streak = old_streak + 1
    streak.previous_streak = 0
    streak.last_restore_date = today
    streak.restores_used_this_month += 1
    
    if streak.current_streak > streak.longest_streak:
        streak.longest_streak = streak.current_streak
        
    await db.commit()
    await db.refresh(streak)
    
    # Invalidate cache
    uid = str(current_user.id)
    await delete_cached(build_cache_key("progress_streak", user_id=uid))
    await delete_cached(build_cache_key("progress_weekly", user_id=uid))
    await delete_cached(build_cache_key("progress_me", user_id=uid))
    
    response_data = {
        'current_streak': streak.current_streak,
        'longest_streak': streak.longest_streak,
        'total_days_active': streak.total_days_active,
        'freeze_count': streak.freeze_count,
        'previous_streak': streak.previous_streak,
        'restores_used_this_month': streak.restores_used_this_month,
        'restores_remaining': max(0, 3 - streak.restores_used_this_month),
        'can_restore': False,
        'is_daily_reward_available': _reward_available(streak, clock),
        **_day_fields(clock),
    }
    
    return ApiResponse(
        success=True,
        message=f"Streak restored to {streak.current_streak} days!",
        data=response_data
    )


@router.post("/streak/claim-daily-reward", response_model=ApiResponse[dict])
async def claim_daily_reward(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Claim the daily login reward based on current streak cycle (1-7 days)
    """
    # The user row first, like every XP award; the rows written below reference it.
    current_user = await lock_reward_user(db, current_user)
    # Locked: the once-a-day check below reads last_reward_claim_date, so two
    # requests in flight together would both see "not claimed" and both pay.
    result = await db.execute(
        select(Streak)
        .where(Streak.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    streak = result.scalar_one_or_none()
    
    if not streak:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No streak record found"
        )
        
    clock = learner_clock(current_user)
    today = clock.today

    if not _active_today(streak, clock):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must complete a learning activity today before claiming your reward"
        )

    if clock.as_day(streak.last_reward_claim_date) == today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already claimed today's reward"
        )
        
    # A streak freeze also sets last_activity_date to today, but no activity row.
    learned_today = await db.execute(
        select(DailyActivity.id).where(
            DailyActivity.user_id == current_user.id,
            DailyActivity.activity_date == today,
        )
    )
    if learned_today.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must complete a learning activity today before claiming your reward"
        )

    # Calculate gems based on streak cycle:
    # 7-day cycle: 5, 10, 15, 20, 25, 30, 50 gems
    rewards_cycle = [5, 10, 15, 20, 25, 30, 50]
    day_index = (streak.current_streak - 1) % 7
    reward_gems = rewards_cycle[day_index]
    
    # Award gems
    wallet, transaction = await WalletCRUD.add_gems(
        db=db,
        user_id=current_user.id,
        amount=reward_gems,
        source="daily_streak_reward",
        description=f"Claimed {reward_gems} gems for day {day_index + 1} of streak",
        commit=False
    )
    
    streak.last_reward_claim_date = today
    await db.commit()
    await db.refresh(streak)

    # Invalidate cache
    uid = str(current_user.id)
    await delete_cached(build_cache_key("progress_streak", user_id=uid))
    await delete_cached(build_cache_key("progress_weekly", user_id=uid))
    await delete_cached(build_cache_key("progress_me", user_id=uid))

    response_data = {
        'gems_awarded': reward_gems,
        'total_gems': wallet.gems,
        'current_streak': streak.current_streak,
        'is_daily_reward_available': False,
    }
    
    return ApiResponse(
        success=True,
        message=f"Successfully claimed {reward_gems} gems!",
        data=response_data
    )
