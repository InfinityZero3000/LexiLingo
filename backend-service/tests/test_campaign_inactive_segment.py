"""`inactive_days` reads what a learner did, not when they last typed a password (real database)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.models.course import Course, Lesson, Unit
from app.models.games import XPTransaction
from app.models.progress import LessonAttempt
from app.models.user import User
from app.services.notification_campaign.segmenter import segment_users

pytestmark = pytest.mark.asyncio


async def _user(db, name, *, joined=90, last_login=None):
    now = datetime.now(UTC)
    user = User(
        email=f"{name}@gmail.com", username=name, hashed_password="x", is_active=True, is_verified=True,
        created_at=now - timedelta(days=joined),
        last_login=now - timedelta(days=last_login) if last_login is not None else None,
    )
    db.add(user)
    await db.flush()
    return user


def _xp(user, days_ago, source="vocabulary"):
    return XPTransaction(
        user_id=user.id, source=source, source_id=f"{source}-{days_ago}", amount=5, base_amount=5,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )


async def test_only_learners_without_recent_activity_are_inactive(db_session):
    studies_daily = await _user(db_session, "daily", last_login=60)
    failed_a_lesson = await _user(db_session, "failed", last_login=60)
    stopped = await _user(db_session, "stopped", last_login=60)
    signed_in_only = await _user(db_session, "looked", last_login=1)
    given_achievement = await _user(db_session, "granted", last_login=60)
    joined_yesterday = await _user(db_session, "new", joined=1)

    course = Course(title="C", description="d", language="en", level="A1")
    db_session.add(course)
    await db_session.flush()
    unit = Unit(course_id=course.id, title="U", order_index=0)
    db_session.add(unit)
    await db_session.flush()
    lesson = Lesson(course_id=course.id, unit_id=unit.id, title="L", order_index=0, content={})
    db_session.add(lesson)
    await db_session.flush()
    db_session.add_all([
        _xp(studies_daily, 0),
        _xp(stopped, 30),
        _xp(given_achievement, 0, source="achievement"),
        LessonAttempt(user_id=failed_a_lesson.id, lesson_id=lesson.id, passed=False),
    ])
    await db_session.commit()

    segment = await segment_users(
        db_session, audience_type="all", filters={"has_fcm_token": False, "inactive_days": 7}
    )

    assert set(segment.user_ids) == {str(u.id) for u in (stopped, signed_in_only, given_achievement)}
    assert str(joined_yesterday.id) not in segment.user_ids
