"""Cold request budgets include SQL issued by authentication."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core import cache
from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import app
from app.models.course import Course, Lesson, Unit
from app.models.progress import DailyActivity, LessonAttempt, Streak, UserCourseProgress
from app.models.rbac import Permission, Role, RolePermission
from app.models.user import User
from app.models.vocabulary import VocabularyItem
from app.services.rank_service import apply_rank_info_to_user, rank_for_user
from app.services.recommendation_client import RecommendationClient

_BASELINE_RESPONSES = {
    "/courses": (
        200,
        {
            "data": [
                {
                    "id": "00000000-0000-0000-0000-000000000002",
                    "title": "Budget course",
                    "description": None,
                    "language": "en",
                    "level": "A1",
                    "category_id": None,
                    "tags": [],
                    "thumbnail_url": None,
                    "total_lessons": 0,
                    "total_xp": 0,
                    "estimated_duration": 0,
                    "is_enrolled": True,
                    "user_progress": 25.0,
                }
            ],
            "pagination": {"page": 1, "page_size": 20, "total": 1, "total_pages": 1},
        },
    ),
    "anonymous /courses": (
        200,
        {
            "data": [
                {
                    "id": "00000000-0000-0000-0000-000000000002",
                    "title": "Budget course",
                    "description": None,
                    "language": "en",
                    "level": "A1",
                    "category_id": None,
                    "tags": [],
                    "thumbnail_url": None,
                    "total_lessons": 0,
                    "total_xp": 0,
                    "estimated_duration": 0,
                    "is_enrolled": None,
                    "user_progress": None,
                }
            ],
            "pagination": {"page": 1, "page_size": 20, "total": 1, "total_pages": 1},
        },
    ),
    "/users/me/level-full": (
        200,
        {
            "data": {
                "numeric_level": 1,
                "current_xp_in_level": 0,
                "xp_for_next_level": 100,
                "level_progress_percent": 0.0,
                "total_xp": 0,
                "cefr_level": "A1",
                "certified_level": "A1",
                "level_verified": True,
                "cefr_name": "Beginner",
                "cefr_progression_source": "profile",
                "xp_derived_cefr_level": "A1",
                "xp_derived_cefr_name": "Beginner",
                "proficiency_level": "A1",
                "proficiency_name": "Beginner",
                "rank": "bronze",
                "rank_name": "Bronze",
                "rank_score": 0.0,
                "rank_color": "#CD7F32",
                "rank_icon": "🥉",
                "rank_icon_url": "https://cdn.jsdelivr.net/gh/InfinityZero3000/LexiLingo@main/flutter-app/assets/ranking/1-bronze.png",
            }
        },
    ),
    "anonymous /users/me/level-full": (
        401,
        {
            "error": {
                "code": "AUTH_INVALID",
                "message": "Not authenticated",
                "details": None,
            }
        },
    ),
}

_BUDGETS = {
    "/courses": 4,
    "/courses/enrolled": 3,
    "/recommendations": 14,
    "/progress/weekly": 2,
    "/progress/streak": 2,
    "/banners/active": 3,
    "/users/me/level-full": 2,
    "/vocabulary/word-of-day": 2,
    "/roadmap": 6,
    "/users/me": 2,
}


@contextmanager
def capture_statements(engine: AsyncEngine) -> Iterator[list[str]]:
    statements: list[str] = []

    def capture(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)


async def _measure_routes(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import recommendation_service

    cache._memory_cache.clear()
    monkeypatch.setattr(cache, "_cache_disabled", lambda: True)
    monkeypatch.setattr(
        recommendation_service, "get_redis", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(RecommendationClient, "rank", AsyncMock(return_value=None))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    user_id, course_id, unit_id, lesson_id, attempt_id = [
        uuid.UUID(int=value) for value in range(1, 6)
    ]
    async with sessions() as db:
        role = Role(name="Learner", slug="user", level=0)
        db.add(role)
        await db.flush()
        learner = User(
            id=user_id,
            email="budget@example.com",
            username="budget",
            hashed_password="hash",
            level="A1",
            certified_level="A1",
            is_active=True,
            is_verified=True,
            role_id=role.id,
        )
        # Steady state: the stored rank already matches, so a read has nothing to heal.
        apply_rank_info_to_user(learner, rank_for_user(learner))
        db.add_all(
            [
                learner,
                Course(
                    id=course_id,
                    title="Budget course",
                    language="en",
                    level="A1",
                    is_published=True,
                ),
            ]
        )
        await db.flush()
        db.add(
            Unit(id=unit_id, course_id=course_id, title="Budget unit", order_index=0)
        )
        await db.flush()
        db.add(
            Lesson(
                id=lesson_id,
                unit_id=unit_id,
                course_id=course_id,
                title="Budget lesson",
                order_index=0,
                lesson_type="vocabulary",
                content={
                    "exercises": [
                        {
                            "id": "00000000-0000-0000-0000-000000000006",
                            "type": "multiple_choice",
                            "correct_answer": "yes",
                            "question": "Yes?",
                            "options": ["yes", "no"],
                        }
                    ]
                },
            )
        )
        await db.flush()
        db.add_all(
            [
                UserCourseProgress(
                    user_id=user_id, course_id=course_id, progress_percentage=25
                ),
                Streak(
                    user_id=user_id,
                    current_streak=2,
                    longest_streak=4,
                    last_activity_date=datetime.now(UTC).date(),
                ),
                DailyActivity(
                    user_id=user_id,
                    activity_date=datetime.now(UTC).date(),
                    xp_earned=20,
                    lessons_completed=1,
                    study_time_minutes=3,
                    daily_goal_met=True,
                ),
                LessonAttempt(
                    id=attempt_id,
                    user_id=user_id,
                    lesson_id=lesson_id,
                    total_questions=1,
                    lives_remaining=3,
                    hints_used=0,
                    score=0,
                    xp_earned=0,
                    time_spent_ms=0,
                    correct_answers=0,
                ),
                VocabularyItem(
                    word="budget",
                    definition="A plan",
                    part_of_speech="noun",
                    difficulty_level="A1",
                ),
            ]
        )
        await db.commit()

    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(user_id)})}"}
    paths = [
        "/courses",
        "/courses/enrolled",
        "/recommendations",
        "/progress/weekly",
        "/progress/streak",
        "/banners/active",
        "/users/me/level-full",
        "/vocabulary/word-of-day",
        f"/learning/courses/{course_id}/roadmap",
        "/users/me",
    ]
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            for path in paths:
                cache._memory_cache.clear()
                with capture_statements(engine) as statements:
                    response = await client.get(f"/api/v1{path}", headers=headers)
                assert response.status_code == 200, (path, response.text)
                print(f"SQL {path}: {len(statements)}")
                if path in ("/courses", "/users/me/level-full"):
                    expected_status, expected_body = _BASELINE_RESPONSES[path]
                    assert response.status_code == expected_status
                    body = response.json()
                    body.pop("meta")
                    assert body == expected_body
                    anonymous = await client.get(f"/api/v1{path}")
                    expected_status, expected_body = _BASELINE_RESPONSES[
                        f"anonymous {path}"
                    ]
                    assert anonymous.status_code == expected_status
                    body = anonymous.json()
                    body.pop("meta")
                    assert body == expected_body
                budget = _BUDGETS["/roadmap" if path.endswith("/roadmap") else path]
                assert len(statements) <= budget, statements
            empty_page = await client.get("/api/v1/courses?page=2", headers=headers)
            assert empty_page.status_code == 200
            assert empty_page.json()["data"] == []
            assert empty_page.json()["pagination"]["total"] == 1
            no_matches = await client.get("/api/v1/courses?language=zz", headers=headers)
            assert no_matches.status_code == 200
            assert no_matches.json()["data"] == []
            assert no_matches.json()["pagination"]["total"] == 0
            other_id = uuid.UUID(int=7)
            async with sessions() as db:
                db.add(
                    User(
                        id=other_id,
                        email="other@example.com",
                        username="other",
                        hashed_password="hash",
                        level="A1",
                        is_active=True,
                    )
                )
                await db.flush()
                db.add(
                    DailyActivity(
                        user_id=other_id,
                        activity_date=datetime.now(UTC).date(),
                        xp_earned=99,
                    )
                )
                await db.commit()
            other_headers = {
                "Authorization": f"Bearer {create_access_token({'sub': str(other_id)})}"
            }
            other_courses = await client.get("/api/v1/courses", headers=other_headers)
            assert other_courses.status_code == 200
            assert other_courses.json()["data"][0]["is_enrolled"] is False
            assert other_courses.json()["data"][0]["user_progress"] is None
            other_week = await client.get(
                "/api/v1/progress/weekly", headers=other_headers
            )
            assert other_week.status_code == 200
            assert other_week.json()["data"]["total_xp"] == 99
            assert other_week.json()["data"]["current_streak"] == 0
            other_roadmap = await client.get(
                f"/api/v1/learning/courses/{course_id}/roadmap", headers=other_headers
            )
            assert other_roadmap.status_code == 200
            assert other_roadmap.json()["data"]["total_xp_earned"] == 0
            assert other_roadmap.json()["data"]["current_streak"] == 0
            other_streak = await client.get(
                "/api/v1/progress/streak", headers=other_headers
            )
            assert other_streak.status_code == 200
            assert other_streak.json()["data"]["current_streak"] == 0
            assert (
                other_streak.json()["data"]["weekly_activity"][
                    datetime.now(UTC).weekday()
                ]
                is True
            )
            # The fast bonus needs a server gap under 30 s; the cold routes
            # above can take longer than that, so the attempt starts now.
            async with sessions() as db:
                await db.execute(
                    update(LessonAttempt)
                    .where(LessonAttempt.id == attempt_id)
                    .values(started_at=datetime.now(UTC))
                )
                await db.commit()
            with capture_statements(engine) as statements:
                response = await client.post(
                    f"/api/v1/learning/attempts/{attempt_id}/answer",
                    headers=headers,
                    json={
                        "question_id": "00000000-0000-0000-0000-000000000006",
                        "question_type": "multiple_choice",
                        "user_answer": "yes",
                        "time_spent_ms": 2000,
                    },
                )
            assert response.status_code == 200, response.text
            print(f"SQL /attempt/answer: {len(statements)}")
            assert len(statements) <= 6, statements
            answer = response.json()["data"]
            assert answer["is_correct"] is True
            assert answer["current_score"] == 100.0
            assert answer["xp_earned"] == 12
            replay = await client.post(
                f"/api/v1/learning/attempts/{attempt_id}/answer",
                headers=headers,
                json={
                    "question_id": "00000000-0000-0000-0000-000000000006",
                    "question_type": "multiple_choice",
                    "user_answer": "no",
                    "time_spent_ms": 2000,
                },
            )
            assert replay.status_code == 200
            assert replay.json()["data"]["question_attempt_id"] == answer["question_attempt_id"]
            assert replay.json()["data"]["xp_earned"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        cache._memory_cache.clear()


async def test_hot_routes_sqlite_statement_budgets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await _measure_routes(engine, monkeypatch)
    finally:
        await engine.dispose()


async def test_hot_routes_postgres_statement_budgets(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _measure_routes(db_engine, monkeypatch)


@pytest.mark.parametrize("optional", [False, True])
async def test_firebase_role_reload_skips_permissions_but_guard_still_queries(
    optional: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.security import HTTPAuthorizationCredentials
    from app.core import dependencies

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            role = Role(name="Admin", slug="admin", level=1)
            permission = Permission(slug="courses:read", name="Read courses", resource="courses", action="read")
            db.add_all([role, permission])
            await db.flush()
            user = User(email="firebase@example.com", username="firebase", hashed_password="hash", is_active=True, role_id=role.id)
            db.add_all([user, RolePermission(role_id=role.id, permission_id=permission.id)])
            await db.commit()
            db.expunge_all()
            monkeypatch.setattr(dependencies, "verify_firebase_token", Mock(return_value={"auth_time": 123}))
            monkeypatch.setattr(dependencies, "get_or_create_user_from_claims", AsyncMock(return_value=user))
            monkeypatch.setattr(dependencies.TokenBlacklist, "is_blacklisted", AsyncMock(return_value=False))
            dependency = dependencies.get_current_user_optional if optional else dependencies.get_current_user
            with capture_statements(engine) as statements:
                loaded = await dependency(
                    credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials="firebase-token"), db=db
                )
            assert loaded is not None and loaded.role.slug == "admin"
            assert len(statements) == 1, statements
            assert "role_permissions" not in statements[0]
            assert await dependencies._has_permission(db, loaded, ("courses:read",))
            assert not await dependencies._has_permission(db, loaded, ("courses:delete",))
    finally:
        await engine.dispose()
