"""Bootstrap reads shared learner facts once and read routes give their connection back.

Runs on its own SQLite file, so it needs no server.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core import cache
from app.core.database import Base, get_db
from app.core.redis import RedisClient
from app.core.security import create_access_token
from app.main import app
from app.models.course import Course, Lesson, Unit
from app.models.gamification import UserWallet
from app.models.proficiency import UserProficiencyProfile
from app.models.progress import DailyActivity, LessonCompletion, Streak, UserCourseProgress
from app.models.rbac import Role
from app.models.user import User
from app.routes import bootstrap, challenges
from app.services.rank_service import apply_rank_info_to_user, rank_for_user

API = "/api/v1"
USER_ID, COURSE_ID, UNIT_ID, LESSON_ID = [uuid.UUID(int=value) for value in range(1, 5)]
BOOTSTRAP_BUDGET = 13
# One quest of each kind that reads a shared row, so the count does not change with the date.
QUESTS = [
    {
        "id": quest_id, "title": quest_id, "description": quest_id, "icon": "x",
        "category": category, "target": 3, "xp_reward": 10,
    }
    for quest_id, category in (("maintain_streak", "streak"), ("complete_lessons", "lesson"))
]


class _CountingRedis:
    """An empty Redis: every command is a miss, and is counted."""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def pipeline(self, *_args: Any, **_kwargs: Any) -> "_Pipeline":
        return _Pipeline(self.calls)

    def __getattr__(self, name: str):
        async def command(*_args: Any, **_kwargs: Any) -> Any:
            self.calls.append(name)
            return 0 if name in ("exists", "delete") else None

        return command


class _Pipeline:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.commands = 0

    async def __aenter__(self) -> "_Pipeline":
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        return None

    def __getattr__(self, name: str):
        def queue(*_args: Any, **_kwargs: Any) -> "_Pipeline":
            self.commands += 1
            return self

        return queue

    async def execute(self) -> list[Any]:
        self.calls.append("pipeline")
        return [[None, None]] + [True] * max(0, self.commands - 1)


@pytest.fixture
async def engine(tmp_path) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/bootstrap.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def sessions(engine: AsyncEngine):
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    async with sessions() as db:
        role = Role(name="Learner", slug="user", level=0)
        db.add(role)
        await db.flush()
        learner = User(
            id=USER_ID, email="boot@example.com", username="boot", hashed_password="hash",
            level="A1", certified_level="A1", is_active=True, is_verified=True, role_id=role.id,
        )
        apply_rank_info_to_user(learner, rank_for_user(learner))
        db.add_all([learner, Course(id=COURSE_ID, title="Course", language="en", level="A1", is_published=True)])
        await db.flush()
        db.add(Unit(id=UNIT_ID, course_id=COURSE_ID, title="Unit", order_index=0))
        await db.flush()
        db.add(Lesson(
            id=LESSON_ID, unit_id=UNIT_ID, course_id=COURSE_ID, title="Lesson",
            order_index=0, lesson_type="vocabulary", content={"exercises": []},
        ))
        await db.flush()
        db.add_all([
            UserCourseProgress(user_id=USER_ID, course_id=COURSE_ID, progress_percentage=25),
            Streak(user_id=USER_ID, current_streak=2, longest_streak=4, last_activity_date=now.date()),
            DailyActivity(user_id=USER_ID, activity_date=now.date(), xp_earned=20, lessons_completed=1),
            LessonCompletion(user_id=USER_ID, lesson_id=LESSON_ID, is_passed=True, best_score=90, completed_at=now),
            UserWallet(user_id=USER_ID, gems=5, total_gems_earned=5, total_gems_spent=0),
            UserProficiencyProfile(user_id=USER_ID, assessed_level="A1"),
        ])
        await db.commit()
    return sessions


@pytest.fixture
def redis_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(cache, "_cache_disabled", lambda: False)
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=_CountingRedis(calls)))
    monkeypatch.setattr(challenges, "get_challenges_for_user", lambda *_args: QUESTS)
    cache._memory_cache.clear()
    return calls


@pytest.fixture
async def client(sessions) -> AsyncIterator[AsyncClient]:
    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(USER_ID)})}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


async def _sections(client: AsyncClient) -> dict:
    response = await client.get(f"{API}/users/me/bootstrap")
    assert response.status_code == 200, response.text
    return response.json()["data"]["sections"]


def _without_clock(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_clock(v) for k, v in value.items() if k not in {"timestamp", "server_time", "request_id"}}
    if isinstance(value, list):
        return [_without_clock(v) for v in value]
    return value


def _capture(engine: AsyncEngine) -> list[str]:
    statements: list[str] = []
    event.listen(
        engine.sync_engine, "before_cursor_execute",
        lambda _conn, _cursor, statement, *_rest: statements.append(statement),
    )
    return statements


def _reads_of(statements: list[str], table: str) -> int:
    return sum(f"FROM {table}" in s.replace("\n", " ") or f"JOIN {table}" in s for s in statements)


@pytest.mark.asyncio
async def test_bootstrap_statement_budget(client, engine, redis_calls):
    statements = _capture(engine)
    sections = await _sections(client)

    failed = {k: v["status"] for k, v in sections.items() if v["status"] != 200}
    assert not failed, failed
    print(f"SQL bootstrap: {len(statements)}; Redis: {len(redis_calls)} {redis_calls}")
    assert len(statements) <= BOOTSTRAP_BUDGET, statements
    # The streak section's join (which weekly repeats for its own date range) is the only streak read.
    assert _reads_of(statements, "streaks") == 2, statements
    assert sum("UNION" in s for s in statements) == 1, statements


@pytest.mark.asyncio
async def test_every_section_matches_its_standalone_endpoint(client, redis_calls):
    sections = await _sections(client)
    for key, section in sections.items():
        alone = await client.get(f"{API}{section['path']}")
        assert alone.status_code == 200, key
        assert _without_clock(section["body"]) == _without_clock(alone.json()), key


@pytest.mark.asyncio
async def test_a_first_streak_row_is_seen_by_the_sections_after_it(client, sessions, redis_calls):
    async with sessions() as db:
        await db.execute(text("delete from streaks"))
        await db.commit()

    sections = await _sections(client)

    assert {s["status"] for s in sections.values()} == {200}
    assert sections["xp_profile"]["body"]["best_streak"] == 0
    async with sessions() as db:
        assert (await db.execute(select(func.count()).select_from(Streak))).scalar_one() == 1


@pytest.mark.asyncio
async def test_a_failing_section_makes_the_later_ones_read_again(client, engine, redis_calls, monkeypatch):
    """The failure follows the streak read: nothing read before it may be served after it."""
    original = bootstrap.progress.get_weekly_progress

    async def broken(*, db, current_user):
        await original(db=db, current_user=current_user)
        await db.execute(text("select * from no_such_table"))

    monkeypatch.setattr(bootstrap.progress, "get_weekly_progress", broken)
    statements = _capture(engine)

    sections = await _sections(client)

    statuses = {key: s["status"] for key, s in sections.items()}
    assert statuses.pop("weekly_progress") == 500
    assert set(statuses.values()) == {200}, statuses
    assert sections["xp_profile"]["body"]["streak_days"] == 2
    assert sections["xp_profile"]["body"]["best_streak"] == 4
    assert _reads_of(statements, "streaks") == 3, statements


@pytest.mark.asyncio
async def test_nothing_is_shared_once_the_request_is_over(sessions):
    from app.services.request_facts import read_completed_lessons, read_streak, shared_facts

    async with sessions() as db:
        with shared_facts(db):
            assert (await read_streak(db, USER_ID)).current_streak == 2
            assert await read_completed_lessons(db, USER_ID) == 1
            await db.execute(text("update streaks set current_streak = 9"))
            assert (await read_streak(db, USER_ID)).current_streak == 2
        assert (await read_streak(db, USER_ID)).current_streak == 9


def _spy_release(monkeypatch: pytest.MonkeyPatch, sessions) -> list[bool]:
    """Whether each request's session still held a transaction when its dependency tore down."""
    held: list[bool] = []

    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session
            held.append(session.in_transaction())
            await session.commit()

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    return held


@pytest.mark.parametrize(
    "path",
    [
        "/notifications",
        "/banners/active",
        "/users/me",
        "/gamification/wallet",
        "/xp/profile",
        "/proficiency/profile",
        "/courses/enrolled",
        "/challenges/daily",
        "/users/me/bootstrap",
    ],
)
@pytest.mark.asyncio
async def test_a_read_route_returns_with_no_open_transaction(client, sessions, redis_calls, monkeypatch, path):
    held = _spy_release(monkeypatch, sessions)

    response = await client.get(f"{API}{path}")

    assert response.status_code == 200, response.text
    assert held == [False]


@pytest.mark.asyncio
async def test_a_warm_daily_challenges_read_calls_redis_without_a_transaction(client, sessions, redis_calls, monkeypatch):
    clock_day = datetime.now(UTC).date().isoformat()
    seen: list[bool] = []
    current: list[AsyncSession] = []

    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            current.append(session)
            yield session
            seen.append(session.in_transaction())

    async def cached(_key: str) -> dict:
        seen.append(current[-1].in_transaction())
        return {"day": clock_day, "progress": {quest["id"]: 1 for quest in QUESTS}}

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setattr(challenges, "get_cached", cached)

    response = await client.get(f"{API}/challenges/daily")

    assert response.status_code == 200, response.text
    assert seen == [False, False]
    assert [c["current"] for c in response.json()["data"]["challenges"]] == [1, 1]
