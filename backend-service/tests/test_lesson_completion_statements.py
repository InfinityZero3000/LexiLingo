"""Finishing a lesson is the core loop: its SQL must not creep back up."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from scripts.backfill_achievements import ACHIEVEMENT_SEED as ACHIEVEMENTS
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.course import Course, Lesson, Unit
from app.models.gamification import Achievement
from app.models.progress import LessonAttempt
from app.models.user import User
from tests.test_hot_route_statements import capture_statements


@pytest.mark.asyncio
async def test_lesson_completion_statement_budget(db_engine):
    sessions = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    async with sessions() as db:
        columns = {c.key for c in Achievement.__table__.columns}
        db.add_all(Achievement(**{k: v for k, v in a.items() if k in columns}) for a in ACHIEVEMENTS)
        user = User(email="q@example.com", username="q", hashed_password="x", level="A1", is_verified=True)
        course = Course(title="C", language="en", level="A1", is_published=True)
        db.add_all([user, course])
        await db.flush()
        unit = Unit(course_id=course.id, title="U", order_index=0)
        db.add(unit)
        await db.flush()
        exercise = {"id": str(uuid.uuid4()), "type": "multiple_choice", "question": "?",
                    "options": ["a", "b"], "correct_answer": "a"}
        lessons = [
            Lesson(unit_id=unit.id, course_id=course.id, title=f"L{i}", order_index=i,
                   lesson_type="vocabulary", xp_reward=10, content={"exercises": [exercise]})
            for i in range(4)
        ]
        db.add_all(lessons)
        await db.flush()
        attempts = [
            LessonAttempt(user_id=user.id, lesson_id=lesson.id, total_questions=1, lives_remaining=3,
                          hints_used=0, score=90, xp_earned=10, time_spent_ms=60_000, correct_answers=1)
            for lesson in lessons
        ]
        db.add_all(attempts)
        await db.commit()

    async def override_db():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}
    counts = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for attempt in attempts[:3]:
                with capture_statements(db_engine) as statements:
                    response = await client.post(f"/api/v1/learning/attempts/{attempt.id}/complete", headers=headers)
                assert response.status_code == 200, response.text
                counts.append(len(statements))
    finally:
        app.dependency_overrides.pop(get_db, None)
    # The first one of the day unlocks badges and opens the day; the rest are what learners repeat.
    assert max(counts[1:]) <= 39, (counts, statements)
