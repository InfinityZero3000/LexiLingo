"""Playability is decided in SQL: listing a course's lessons must not load their content."""

import re
import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import null, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import app
from app.models.course import Course, Lesson, Unit
from app.models.progress import LessonAttempt, LessonCompletion, UserCourseProgress
from app.models.user import User
from app.services.lesson_unlock import is_lesson_locked, playable_lessons
from app.services.recommendation_service import _lesson_candidates
from tests.test_hot_route_statements import capture_statements

_PLAYABLE = {"exercises": [{"id": "e1", "type": "multiple_choice", "concept_id": "grammar:past_simple"}]}
_UNPLAYABLE = [None, {}, {"exercises": None}, {"exercises": "bad"}, {"exercises": []}, {"exercises": {"a": 1}}, "scalar", []]


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


def _content_reads(statements: list[str]) -> list[str]:
    return [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith("SELECT")
        and re.search(r"lessons(_\d+)?\.content\b", statement.split("FROM", 1)[0])
    ]


async def _seed(db: AsyncSession) -> tuple[User, Course, list[Lesson], LessonAttempt]:
    """Two units stored out of order; only A, B and C are playable."""
    user = User(email="p@example.com", username="p", hashed_password="x", level="A1", is_verified=True)
    course = Course(title="C", language="en", level="A1", is_published=True)
    db.add_all([user, course])
    await db.flush()
    second = Unit(course_id=course.id, title="second", order_index=2)
    first = Unit(course_id=course.id, title="first", order_index=1)
    empty = Unit(course_id=course.id, title="empty", order_index=0)
    db.add_all([second, first, empty])
    await db.flush()

    def lesson(unit: Unit, title: str, order: int, content: object) -> Lesson:
        row = Lesson(unit_id=unit.id, course_id=course.id, title=title, order_index=order, content=content)
        db.add(row)
        return row

    c = lesson(second, "C", 0, _PLAYABLE)
    b = lesson(first, "B", 20, _PLAYABLE)
    a = lesson(first, "A", 10, _PLAYABLE)
    hidden = [lesson(empty, f"hidden-{i}", i, content) for i, content in enumerate(_UNPLAYABLE)]
    hidden.append(lesson(first, "hidden-between", 15, {"exercises": []}))
    await db.flush()
    # A stale counter must not make a lesson playable, nor a SQL NULL one.
    await db.execute(update(Lesson).values(total_exercises=999))
    await db.execute(update(Lesson).where(Lesson.id == hidden[0].id).values(content=null()))
    db.add(UserCourseProgress(user_id=user.id, course_id=course.id))
    attempt = LessonAttempt(
        user_id=user.id, lesson_id=a.id, total_questions=1, lives_remaining=3,
        hints_used=0, score=90, xp_earned=10, time_spent_ms=60_000, correct_answers=1,
    )
    db.add(attempt)
    await db.commit()
    return user, course, [a, b, c], attempt


async def test_rows_follow_learning_order_and_carry_no_content(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        _, course, lessons, _ = await _seed(db)
        rows = await playable_lessons(db, [course.id])
    assert [row.id for row in rows] == [lesson.id for lesson in lessons]
    assert [row.Unit.title for row in rows] == ["first", "first", "second"]
    with pytest.raises(AttributeError):
        rows[0].content


async def test_ties_are_broken_by_unit_and_lesson_id(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        course = Course(title="T", language="en", level="A1", is_published=True)
        db.add(course)
        await db.flush()
        units = [Unit(id=uuid.UUID(int=n), course_id=course.id, title=str(n), order_index=0) for n in (2, 1)]
        db.add_all(units)
        await db.flush()
        for unit, number in [(units[0], 40), (units[0], 30), (units[1], 20), (units[1], 10)]:
            db.add(Lesson(id=uuid.UUID(int=number), unit_id=unit.id, course_id=course.id,
                          title=str(number), order_index=0, content=_PLAYABLE))
        await db.flush()
        rows = await playable_lessons(db, [course.id])
    assert [row.title for row in rows] == ["10", "20", "30", "40"]


async def test_lock_check_and_home_candidates_leave_content_in_the_database(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        user, _, (a, b, _c), _ = await _seed(db)
    async with sessions() as db:
        with capture_statements(engine) as statements:
            assert await is_lesson_locked(db, user.id, b) is True
            assert await is_lesson_locked(db, user.id, a) is False
        assert _content_reads(statements) == []
    async with sessions() as db:
        with capture_statements(engine) as statements:
            candidates = await _lesson_candidates(db, user.id)
    assert [(c["title"], c["concept_ids"]) for c in candidates] == [("A", ["grammar:past_simple"])]
    reads = _content_reads(statements)
    assert len(reads) == 1 and "WHERE lessons.id IN" in reads[0], reads


async def test_course_pages_and_completion_leave_content_in_the_database(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with sessions() as db:
        user, course, (a, b, c), attempt = await _seed(db)

    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with capture_statements(engine) as statements:
                done = await client.post(f"/api/v1/learning/attempts/{attempt.id}/complete", headers=headers)
            assert done.status_code == 200, done.text
            reads = _content_reads(statements)
            assert len(reads) == 1 and "WHERE lessons.id =" in reads[0], reads
            listings = [s for s in statements if s.startswith("SELECT lessons.id \n") and "ORDER BY units.order_index" in s]
            assert len(listings) == 1, listings

            with capture_statements(engine) as statements:
                replay = await client.post(f"/api/v1/learning/attempts/{attempt.id}/complete", headers=headers)
            assert replay.status_code == 200, replay.text
            assert sum("ORDER BY units.order_index" in s for s in statements) == 1
            for response in (done, replay):
                data = response.json()["data"]
                assert data["next_lesson_unlocked"] == str(b.id)
                assert data["course_progress"] == pytest.approx(100 / 3)

            with capture_statements(engine) as statements:
                road = await client.get(f"/api/v1/learning/courses/{course.id}/roadmap", headers=headers)
                detail = await client.get(f"/api/v1/courses/{course.id}", headers=headers)
                anonymous = await client.get(f"/api/v1/courses/{course.id}")
            assert _content_reads(statements) == []
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert road.status_code == detail.status_code == anonymous.status_code == 200, (road.text, detail.text)
    road_data, detail_data = road.json()["data"], detail.json()["data"]
    assert (road_data["total_lessons"], road_data["completed_lessons"], road_data["total_units"]) == (3, 1, 2)
    assert [(u["unit_number"], u["title"], u["total_lessons"]) for u in road_data["units"]] == [
        (1, "first", 2), (2, "second", 1)
    ]
    road_lessons = [l for u in road_data["units"] for l in u["lessons"]]
    assert [(l["title"], l["lesson_number"], l["is_locked"], l["is_completed"]) for l in road_lessons] == [
        ("A", 1, False, True), ("B", 2, False, False), ("C", 1, True, False)
    ]
    assert [u["title"] for u in detail_data["units"]] == ["first", "second"]
    detail_lessons = [l for u in detail_data["units"] for l in u["lessons"]]
    assert [(l["title"], l["order_index"], l["is_locked"], l["is_completed"]) for l in detail_lessons] == [
        ("A", 10, False, True), ("B", 20, False, False), ("C", 0, True, False)
    ]
    assert road_data["current_streak"] == 1
    assert detail_data["user_progress"] == pytest.approx(100 / 3)
    public = [l for u in anonymous.json()["data"]["units"] for l in u["lessons"]]
    assert [(l["title"], l["is_locked"]) for l in public] == [("A", False), ("B", False), ("C", False)]
