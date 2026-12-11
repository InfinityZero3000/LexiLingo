"""SQLite request regressions for learner response caching and write invalidation."""

from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import cache
from app.core.database import Base
from app.core.token_blacklist import TokenBlacklist
from app.models.banner import Banner
from app.models.course import Course
from app.models.course_category import CourseCategory
from app.models.entitlement import UserEntitlement
from app.models.progress import UserCourseProgress
from app.models.rbac import AuditLog, Permission, Role, RolePermission
from app.models.user import User
from tests.test_learner_view_cache import FakeRedis


@pytest.fixture
def redis_cache(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    redis = FakeRedis()
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=redis))
    return redis


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        model.__table__
        for model in (
            Role,
            Permission,
            RolePermission,
            User,
            CourseCategory,
            Course,
            UserCourseProgress,
            Banner,
            UserEntitlement,
            AuditLog,
        )
    ]
    async with engine.begin() as connection:
        await connection.run_sync(lambda conn: Base.metadata.create_all(conn, tables=tables))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def cache_and_blacklist(redis_cache: FakeRedis, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TokenBlacklist, "is_blacklisted", AsyncMock(return_value=False))


async def test_enrollment_read_your_writes_and_identical_hit(
    async_client: AsyncClient,
    auth_headers: dict,
    test_course: Course,
    db_session: AsyncSession,
) -> None:
    first = await async_client.get("/api/v1/courses/enrolled", headers=auth_headers)
    assert first.status_code == 200, first.text
    assert first.json()["data"] == []
    enrolled = await async_client.post(
        f"/api/v1/courses/{test_course.id}/enroll", headers=auth_headers
    )
    assert enrolled.status_code == 200, enrolled.text
    miss = await async_client.get("/api/v1/courses/enrolled", headers=auth_headers)
    statements: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        hit = await async_client.get("/api/v1/courses/enrolled", headers=auth_headers)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert hit.status_code == miss.status_code == 200
    assert hit.json()["data"] == miss.json()["data"]
    assert hit.json()["pagination"] == miss.json()["pagination"]
    assert [row["id"] for row in hit.json()["data"]] == [str(test_course.id)]
    assert not any("user_course_progress" in sql for sql in statements)
    assert any("users" in sql for sql in statements)
    assert hit.json()["meta"]["request_id"] != miss.json()["meta"]["request_id"]


async def test_enrolled_pages_are_separate(
    async_client: AsyncClient,
    auth_headers: dict,
    test_user: User,
    test_course: Course,
    db_session: AsyncSession,
) -> None:
    second = Course(title="Second cache course", language="en", level="A1", is_published=True)
    db_session.add(second)
    await db_session.flush()
    db_session.add_all(
        [
            UserCourseProgress(user_id=test_user.id, course_id=test_course.id),
            UserCourseProgress(user_id=test_user.id, course_id=second.id),
        ]
    )
    await db_session.commit()
    first_page = await async_client.get(
        "/api/v1/courses/enrolled?page=1&page_size=1", headers=auth_headers
    )
    second_page = await async_client.get(
        "/api/v1/courses/enrolled?page=2&page_size=1", headers=auth_headers
    )
    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["data"][0]["id"] != second_page.json()["data"][0]["id"]


async def test_redis_down_request_still_succeeds(
    async_client: AsyncClient,
    auth_headers: dict,
    redis_cache: FakeRedis,
) -> None:
    redis_cache.fail = "get"
    response = await async_client.get("/api/v1/courses/enrolled", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"] == []
