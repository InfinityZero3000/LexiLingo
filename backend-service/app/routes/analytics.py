"""
Admin Analytics Routes
Endpoints for dashboard charts, user metrics, content performance, and vocabulary analytics.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, Text, and_, case, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_resource
from app.core.real_users import analytics_user_clause
from app.models.course import Course, Lesson
from app.models.games import XPTransaction
from app.models.progress import (
    DailyActivity,
    LessonAttempt,
    LessonCompletion,
    UserCourseProgress,
    UserProgress,
)
from app.models.user import User
from app.services.learning_outcomes import learning_outcomes_report
from app.services.xp_service import NON_LEAGUE_SOURCES
from app.models.vocabulary import UserVocabulary, VocabularyItem

router = APIRouter(prefix="/admin/analytics", tags=["Analytics"])


# ============================================================================
# Dashboard Analytics
# ============================================================================

LESSONS_LISTED = 20

@router.get("/dashboard/kpis")
async def get_dashboard_kpis(
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get key performance indicators for the main dashboard.
    """
    # Total users
    total_users = await db.scalar(select(func.count(User.id)))

    # Active users in last 7 days
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)
    active_users_7d = await db.scalar(
        select(func.count(func.distinct(DailyActivity.user_id)))
        .where(DailyActivity.activity_date >= seven_days_ago.date())
    )

    # Total courses
    total_courses = await db.scalar(
        select(func.count(Course.id)).where(Course.is_published == True)
    )

    # Total lessons completed today
    today = datetime.now(timezone.utc).date()
    lessons_completed_today = await db.scalar(
        select(func.count(LessonCompletion.id))
        .where(func.date(LessonCompletion.completed_at) == today)
    )

    # Average DAU in last 30 days
    thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
    dau_data = await db.execute(
        select(
            DailyActivity.activity_date,
            func.count(func.distinct(DailyActivity.user_id)).label("dau")
        )
        .where(DailyActivity.activity_date >= thirty_days_ago.date())
        .group_by(DailyActivity.activity_date)
    )
    dau_list = [row.dau for row in dau_data.fetchall()]
    avg_dau_30d = sum(dau_list) / len(dau_list) if dau_list else 0

    return {
        "kpis": {
            "total_users": total_users or 0,
            "active_users_7d": active_users_7d or 0,
            "total_courses": total_courses or 0,
            "total_lessons_completed_today": lessons_completed_today or 0,
            "avg_dau_30d": avg_dau_30d,
        }
    }


@router.get("/dashboard/user-growth")
async def get_user_growth(
    days: int = Query(30, ge=7, le=90),
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get user growth data for the specified number of days.
    Returns daily new users and cumulative total users.
    """
    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days)

    # Get daily registrations
    daily_signups = await db.execute(
        select(
            func.date(User.created_at).label("date"),
            func.count(User.id).label("new_users")
        )
        .where(func.date(User.created_at) >= start_date)
        .group_by(func.date(User.created_at))
        .order_by(func.date(User.created_at))
    )

    signup_dict = {row.date: row.new_users for row in daily_signups.fetchall()}

    # Get total users up to start date
    initial_total = await db.scalar(
        select(func.count(User.id))
        .where(func.date(User.created_at) < start_date)
    ) or 0

    # Build daily data
    data = []
    running_total = initial_total
    current_date = start_date

    while current_date <= end_date:
        new_users = signup_dict.get(current_date, 0)
        running_total += new_users
        data.append({
            "date": current_date.isoformat(),
            "new_users": new_users,
            "total_users": running_total,
        })
        current_date += timedelta(days=1)

    return {"data": data}


@router.get("/dashboard/engagement")
async def get_engagement(
    weeks: int = Query(12, ge=4, le=52),
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get DAU, WAU, MAU engagement metrics by week.
    """
    end_date = datetime.now(timezone.utc).date()
    ranges = []
    expressions = []
    for index, i in enumerate(reversed(range(weeks))):
        week_end = end_date - timedelta(weeks=i)
        week_start = week_end - timedelta(days=7)
        month_start = week_end - timedelta(days=30)
        week_condition = and_(
            DailyActivity.activity_date >= week_start,
            DailyActivity.activity_date < week_end,
        )
        month_condition = and_(
            DailyActivity.activity_date >= month_start,
            DailyActivity.activity_date < week_end,
        )
        active_days = func.count(
            func.distinct(case((week_condition, DailyActivity.activity_date)))
        )
        expressions.extend((
            (
                func.count(case((week_condition, DailyActivity.id))) * 1.0
                / func.nullif(active_days, 0)
            ).label(f"dau_{index}"),
            func.count(
                func.distinct(case((week_condition, DailyActivity.user_id)))
            ).label(f"wau_{index}"),
            func.count(
                func.distinct(case((month_condition, DailyActivity.user_id)))
            ).label(f"mau_{index}"),
        ))
        ranges.append((week_start, week_end))

    range_start = ranges[0][1] - timedelta(days=30)
    metrics = (
        await db.execute(
            select(*expressions).where(
                DailyActivity.activity_date >= range_start,
                DailyActivity.activity_date < end_date,
            )
        )
    ).one()._mapping

    data = []
    for index, (week_start, week_end) in enumerate(ranges):
        data.append({
            "week": f"{week_start.strftime('%d/%m')} - {week_end.strftime('%d/%m')}",
            "dau": int(metrics[f"dau_{index}"] or 0),
            "wau": metrics[f"wau_{index}"] or 0,
            "mau": metrics[f"mau_{index}"] or 0,
        })

    return {"data": data}


@router.get("/dashboard/course-popularity")
async def get_course_popularity(
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get top 6 courses by enrollment count.
    """
    result = await db.execute(
        select(
            Course.title,
            func.count(UserCourseProgress.id).label("enrollments")
        )
        .join(UserCourseProgress, UserCourseProgress.course_id == Course.id)
        .where(Course.is_published == True)
        .group_by(Course.id, Course.title)
        .order_by(func.count(UserCourseProgress.id).desc())
        .limit(6)
    )

    data = [
        {
            "course_title": row.title,
            "enrollments": row.enrollments,
        }
        for row in result.fetchall()
    ]

    return {"data": data}


@router.get("/dashboard/completion-funnel")
async def get_completion_funnel(
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get course completion funnel: Enrolled → Started → 50% → Completed.
    """
    # Total enrollments
    total_enrolled = await db.scalar(
        select(func.count(UserCourseProgress.id))
    ) or 1  # Avoid division by zero

    # Started (has progress > 0)
    started = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(UserCourseProgress.progress_percentage > 0)
    ) or 0

    # 50% complete
    halfway = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(UserCourseProgress.progress_percentage >= 50)
    ) or 0

    # Completed
    completed = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(UserCourseProgress.progress_percentage >= 100)
    ) or 0

    data = [
        {
            "stage": "Đăng ký",
            "count": total_enrolled,
            "percentage": 100.0,
        },
        {
            "stage": "Bắt đầu",
            "count": started,
            "percentage": (started / total_enrolled * 100) if total_enrolled else 0,
        },
        {
            "stage": "50% hoàn thành",
            "count": halfway,
            "percentage": (halfway / total_enrolled * 100) if total_enrolled else 0,
        },
        {
            "stage": "Hoàn thành",
            "count": completed,
            "percentage": (completed / total_enrolled * 100) if total_enrolled else 0,
        },
    ]

    return {"data": data}


# ============================================================================
# Activation funnel and cohort retention
# ============================================================================

RETENTION_HORIZONS = (1, 7, 30)


def _has(model, *conditions):
    return exists().where(model.user_id == User.id, *conditions)


FUNNEL_STEPS: list[tuple[str, str, str]] = [
    ("signed_up", "Signed up", "Real account created inside the window; seed and demo emails excluded."),
    (
        "email_verified",
        "Email verified",
        "users.is_verified is true. Google sign-ins are verified on creation, so the breakdown "
        "separates accounts that carry a Google provider from the rest.",
    ),
    ("onboarding_completed", "Onboarding completed", "users.is_onboarding_completed is true."),
    ("enrolled", "Enrolled in a course", "At least one user_course_progress row."),
    (
        "lesson_started",
        "Started a lesson",
        "At least one lesson_attempts row, or a user_progress row that is in_progress or completed.",
    ),
    (
        "lesson_completed",
        "Completed a lesson",
        "A passed lesson_completions row, a passed lesson_attempts row, or a user_progress row that is completed.",
    ),
]


def _funnel_conditions() -> dict[str, object]:
    google = cast(User.provider, Text).like('%"google"%')
    return {
        "signed_up": User.id.is_not(None),
        "email_verified": User.is_verified.is_(True),
        "verified_google": and_(User.is_verified.is_(True), google),
        "onboarding_completed": User.is_onboarding_completed.is_(True),
        "enrolled": _has(UserCourseProgress),
        "lesson_started": or_(
            _has(LessonAttempt),
            _has(UserProgress, UserProgress.status.in_(("in_progress", "completed"))),
        ),
        "lesson_completed": or_(
            _has(LessonCompletion, LessonCompletion.is_passed.is_(True)),
            _has(LessonAttempt, LessonAttempt.passed.is_(True)),
            _has(UserProgress, UserProgress.status == "completed"),
        ),
    }


def _ratio(num: int, den: int) -> float | None:
    return round(num / den * 100, 1) if den else None


def _active_on(day):
    """The learner did something on this UTC day: earned league XP or started a lesson, even a failed one.

    daily_activities is not used: achievement XP and the weekly settlement write it for
    people who never opened the app.
    """
    nxt = day + 1
    return or_(
        exists().where(
            XPTransaction.user_id == User.id,
            XPTransaction.created_at >= day,
            XPTransaction.created_at < nxt,
            XPTransaction.source.not_in(NON_LEAGUE_SOURCES),
        ),
        exists().where(
            LessonAttempt.user_id == User.id,
            LessonAttempt.started_at >= day,
            LessonAttempt.started_at < nxt,
        ),
    )


@router.get("/dashboard/activation-funnel")
async def get_activation_funnel(
    days: int = Query(90, ge=7, le=365),
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Activation funnel and weekly signup-cohort retention for real users."""
    today = datetime.now(timezone.utc).date()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    in_window = and_(analytics_user_clause(), User.created_at >= since)

    conditions = _funnel_conditions()
    keys = list(conditions)
    row = (
        await db.execute(
            select(*[func.count().filter(conditions[k]).label(k) for k in keys]).where(in_window)
        )
    ).one()
    counts = {k: int(getattr(row, k) or 0) for k in keys}

    steps = []
    prev: int | None = None
    for key, label, definition in FUNNEL_STEPS:
        count = counts[key]
        step = {
            "key": key,
            "label": label,
            "definition": definition,
            "count": count,
            "pct_of_first": _ratio(count, counts["signed_up"]),
            "pct_of_previous": None if prev is None else _ratio(count, prev),
        }
        if key == "email_verified":
            step["breakdown"] = {
                "with_google_provider": counts["verified_google"],
                "without_google_provider": count - counts["verified_google"],
            }
        steps.append(step)
        prev = count

    signup_day = cast(User.created_at, Date)
    cohort_cols = [
        cast(func.date_trunc("week", User.created_at), Date).label("week_start"),
        func.count().label("size"),
    ]
    for n in RETENTION_HORIZONS:
        eligible = signup_day + n < today
        retained = _active_on(signup_day + n)
        cohort_cols.append(func.count().filter(eligible).label(f"d{n}_eligible"))
        cohort_cols.append(func.count().filter(and_(eligible, retained)).label(f"d{n}_retained"))
    rows = (
        await db.execute(
            select(*cohort_cols).where(in_window).group_by("week_start").order_by("week_start")
        )
    ).all()

    cohorts = []
    totals = {n: [0, 0] for n in RETENTION_HORIZONS}
    for r in rows:
        item: dict = {"week_start": r.week_start.isoformat(), "size": int(r.size)}
        for n in RETENTION_HORIZONS:
            eligible_n = int(getattr(r, f"d{n}_eligible"))
            retained_n = int(getattr(r, f"d{n}_retained"))
            totals[n][0] += eligible_n
            totals[n][1] += retained_n
            item[f"d{n}"] = {
                "eligible": eligible_n,
                "retained": retained_n,
                "rate": _ratio(retained_n, eligible_n),
            }
        cohorts.append(item)

    return {
        "window_days": days,
        "steps": steps,
        "cohorts": cohorts,
        "retention_totals": {
            f"d{n}": {"eligible": e, "retained": k, "rate": _ratio(k, e)} for n, (e, k) in totals.items()
        },
        "retention_definition": (
            "Cohort = ISO week (Monday start) of signup. Dn is retained when the user earned league XP "
            "(anything but achievement rewards) or started a lesson exactly n calendar days (UTC) after "
            "signup day. Seed and test-role accounts are excluded. Only users whose "
            "day n has fully elapsed are eligible; rate = retained / eligible, null when nobody is "
            "eligible yet."
        ),
    }


@router.get("/learning-outcomes")
async def get_learning_outcomes(
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delayed retention on objectively graded reviews, plus ERR_k; same real-user filter as the other analytics, minus test-role accounts."""
    until = until or datetime.now(timezone.utc)
    since = since or until - timedelta(days=90)
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    if since >= until:
        raise HTTPException(status_code=422, detail="since must be earlier than until")
    return await learning_outcomes_report(db, since, until)


# ============================================================================
# User Analytics
# ============================================================================


# ============================================================================
# Content Performance
# ============================================================================

@router.get("/content-performance")
async def get_content_performance(
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get course and lesson performance metrics.
    """
    # Course performance
    course_result = await db.execute(
        select(
            Course.id,
            Course.title,
            func.count(func.distinct(UserCourseProgress.id)).label("enrollments"),
            func.count(
                case((UserCourseProgress.progress_percentage >= 100, 1))
            ).label("completions"),
        )
        .outerjoin(UserCourseProgress, UserCourseProgress.course_id == Course.id)
        .where(Course.is_published == True)
        .group_by(Course.id, Course.title)
    )

    # Attempts are pruned after 400 days (retention_service), so this is a rolling year, not all time.
    finished = LessonAttempt.finished_at >= datetime.now(timezone.utc) - timedelta(days=365)
    score_rows = await db.execute(
        select(Lesson.course_id, func.avg(LessonAttempt.score), func.avg(LessonAttempt.time_spent_ms))
        .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
        .where(finished)
        .group_by(Lesson.course_id)
    )
    by_course = {course_id: (score, ms) for course_id, score, ms in score_rows.all()}

    courses = []
    for row in course_result.fetchall():
        completion_rate = (row.completions / row.enrollments * 100) if row.enrollments > 0 else 0
        score, spent_ms = by_course.get(row.id, (None, None))
        courses.append({
            "course_id": str(row.id),
            "course_title": row.title,
            "enrollments": row.enrollments,
            "completions": row.completions,
            "completion_rate": completion_rate,
            "avg_score": round(float(score or 0), 1),
            # Per lesson sitting, which is what the app times.
            "avg_time_minutes": round(float(spent_ms or 0) / 60_000, 1),
        })

    attempts = func.count(LessonAttempt.id)
    lesson_rows = await db.execute(
        select(
            Lesson.id,
            Lesson.title,
            attempts.label("attempts"),
            func.count(case((LessonAttempt.passed.is_(True), 1))).label("completions"),
            func.avg(LessonAttempt.score).label("avg_score"),
        )
        .join(LessonAttempt, LessonAttempt.lesson_id == Lesson.id)
        .where(finished)
        .group_by(Lesson.id, Lesson.title)
        .order_by(attempts.desc(), Lesson.title)
        .limit(LESSONS_LISTED)
    )
    lessons = [
        {
            "lesson_id": str(row.id),
            "lesson_title": row.title,
            "attempts": row.attempts,
            "completions": row.completions,
            "avg_score": round(float(row.avg_score or 0), 1),
        }
        for row in lesson_rows.all()
    ]

    return {
        "courses": courses,
        "lessons": lessons,
    }


# ============================================================================
# Vocabulary Effectiveness
# ============================================================================

@router.get("/vocabulary-effectiveness")
async def get_vocabulary_effectiveness(
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get vocabulary mastery statistics and hardest words.
    """
    # Total vocabulary items
    total_words = await db.scalar(
        select(func.count(VocabularyItem.id))
    ) or 0

    # Average mastery rate (users with mastery_level >= 3)
    total_user_vocab = await db.scalar(
        select(func.count(UserVocabulary.id))
    ) or 1

    mastered_count = await db.scalar(
        select(func.count(UserVocabulary.id))
        .where(UserVocabulary.status == 'mastered')
    ) or 0

    avg_mastery_rate = (mastered_count / total_user_vocab * 100) if total_user_vocab > 0 else 0

    # Average reviews to master
    avg_reviews = await db.scalar(
        select(func.avg(UserVocabulary.total_reviews))
        .where(UserVocabulary.status == 'mastered')
    ) or 0

    # Hardest words (lowest mastery rate)
    hardest_result = await db.execute(
        select(
            VocabularyItem.word,
            func.count(UserVocabulary.id).label("total"),
            func.count(
                case((UserVocabulary.status == 'mastered', 1))
            ).label("mastered"),
            func.avg(UserVocabulary.total_reviews).label("avg_reviews"),
        )
        .join(UserVocabulary, UserVocabulary.vocabulary_id == VocabularyItem.id)
        .group_by(VocabularyItem.id, VocabularyItem.word)
        .having(func.count(UserVocabulary.id) >= 5)  # At least 5 users
        .order_by((func.count(case((UserVocabulary.status == 'mastered', 1))) * 1.0 / func.count(UserVocabulary.id)).asc(), VocabularyItem.word)
        .limit(10)
    )

    hardest_words = []
    for row in hardest_result.fetchall():
        mastery_rate = (row.mastered / row.total * 100) if row.total > 0 else 0
        hardest_words.append({
            "word": row.word,
            "mastery_rate": mastery_rate,
            "avg_reviews": round(float(row.avg_reviews or 0), 1),
        })

    return {
        "total_words": total_words,
        "avg_mastery_rate": avg_mastery_rate,
        "avg_reviews_to_master": avg_reviews,
        "hardest_words": hardest_words,
    }
