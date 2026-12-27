"""Regression coverage for the completion route's narrow read projections."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient
from sqlalchemy import event, null, select, update
from sqlalchemy.dialects.postgresql.asyncpg import dialect as asyncpg_dialect
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.core import cache
from app.core.database import Base
from app.crud.progress import ProgressCRUD
from app.models.course import Course, Lesson, Unit
from app.models.gamification import Achievement, ShopItem, UserAchievement, UserInventory
from app.models.progress import LessonAttempt, LessonCompletion
from app.models.user import User
from app.services.achievement_checker_service import AchievementCheckerService
from app.services.item_effects_service import ItemEffectsService
from app.services.lesson_unlock import next_playable_lesson_id, playable_lesson_ids, playable_lessons
from app.services.xp_service import invalidate_reward_caches


def _playable_in_python(units: list[Unit]) -> list[Lesson]:
    """The rule the SQL projection replaced: the oracle for it."""
    return [
        lesson
        for unit in sorted(units, key=lambda u: u.order_index)
        for lesson in sorted((row for row in unit.lessons if row.exercise_count > 0), key=lambda row: row.order_index)
    ]


async def _projection_parity(db: AsyncSession, course: Course, user: User) -> None:
    units = [Unit(course_id=course.id, title=f"Unit {order}", order_index=order) for order in (20, 5, 12, 12)]
    db.add_all(units)
    await db.flush()
    contents = [None, {}, {"exercises": None}, {"exercises": "bad"}, {"exercises": []}, {"exercises": {}}, "scalar", [], {"exercises": [{"id": "yes"}]}]
    lessons = []
    for unit in units:
        for index, content in enumerate(contents):
            lesson = Lesson(course_id=course.id, unit_id=unit.id, title=f"Lesson {index}", order_index=30-index, content=content)
            db.add(lesson)
            lessons.append(lesson)
    await db.flush()
    for lesson in lessons:
        await db.execute(update(Lesson).where(Lesson.id == lesson.id).values(total_exercises=999))
    await db.execute(update(Lesson).where(Lesson.id == lessons[0].id).values(content=null()))
    ordered_units = (await db.execute(select(Unit).where(Unit.course_id == course.id).options(selectinload(Unit.lessons)))).scalars().all()
    expected = [lesson.id for lesson in _playable_in_python(sorted(ordered_units, key=lambda unit: unit.id))]
    assert len(expected) == 4
    unit_of = {lesson.id: lesson.unit_id for lesson in lessons}
    seen = [unit_of[i] for i in expected]
    assert len(set(seen)) == 4
    assert await playable_lesson_ids(db, course.id) == expected
    assert [row.id for row in await playable_lessons(db, [course.id])] == expected
    db.add(LessonCompletion(user_id=user.id, lesson_id=expected[0], is_passed=True, best_score=80))
    db.add(LessonCompletion(user_id=user.id, lesson_id=expected[1], is_passed=False, best_score=40))
    db.add(LessonCompletion(user_id=user.id, lesson_id=lessons[0].id, is_passed=True, best_score=100))
    await db.flush()
    assert await ProgressCRUD.calculate_course_progress(db, str(user.id), str(course.id)) == pytest.approx(25.0)
    by_id = {lesson.id: lesson for lesson in lessons}
    assert await next_playable_lesson_id(db, by_id[expected[0]]) == expected[1]
    assert await next_playable_lesson_id(db, by_id[expected[1]]) == expected[2]
    assert await next_playable_lesson_id(db, by_id[expected[-1]]) is None
    assert await next_playable_lesson_id(db, lessons[0]) is None
    missing = Lesson(id=uuid.uuid4(), unit_id=uuid.uuid4(), course_id=course.id)
    assert await next_playable_lesson_id(db, missing) is None
    for lesson in lessons:
        lesson.content = {}
    await db.flush()
    assert await playable_lesson_ids(db, course.id) == []
    assert await ProgressCRUD.calculate_course_progress(db, str(user.id), str(course.id)) == 0.0


async def test_playable_projection_matches_roadmap_on_postgres(db_session: AsyncSession, test_course: Course, test_user: User) -> None:
    await _projection_parity(db_session, test_course, test_user)


async def test_playable_projection_matches_roadmap_on_sqlite() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            course = Course(title="SQLite course", language="en", level="A1")
            user = User(email="projection@example.com", username="projection", hashed_password="hash")
            db.add_all([course, user])
            await db.flush()
            await _projection_parity(db, course, user)
    finally:
        await engine.dispose()


async def test_complete_has_only_its_current_lesson_content_read(async_client: AsyncClient, db_session: AsyncSession, db_engine: AsyncEngine, auth_headers: dict[str, str], test_lesson_attempt: LessonAttempt) -> None:
    test_lesson_attempt.score = 100
    test_lesson_attempt.xp_earned = 24
    await db_session.commit()
    statements: list[str] = []

    def capture(connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool) -> None:
        statements.append(statement)

    event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
    try:
        response = await async_client.post(f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete", headers=auth_headers)
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
    assert response.status_code == 200, response.text
    content_reads = [statement for statement in statements if statement.lstrip().upper().startswith("SELECT") and "lessons.content" in statement.split("FROM", 1)[0]]
    assert len(content_reads) == 1, content_reads
    assert "WHERE lessons.id =" in content_reads[0]
    print(f"Completion statements measured after: {len(statements)}; current-lesson content reads: {len(content_reads)}")


@pytest.mark.parametrize(("boosts", "expected"), [([], 1.0), ([("double_xp", {"multiplier": 4}, -1, True)], 1.0), ([("streak_freeze", {"multiplier": 8}, 1, True)], 1.0), ([("double_xp", {"multiplier": 2.5}, 1, True), ("double_xp", {"multiplier": 3.5}, 1, True)], 3.5), ([("double_xp", {}, 1, True)], 2.0), ([("double_xp", {"multiplier": 0.5}, 1, True)], 1.0), ([("double_xp", {"multiplier": 9}, 1, False)], 1.0)])
async def test_multiplier_uses_only_active_unexpired_double_xp(db_session: AsyncSession, test_user: User, boosts: list[tuple[str, dict[str, Any], int, bool]], expected: float) -> None:
    for item_type, effects, days, active in boosts:
        item = ShopItem(name=item_type, description="boost", item_type=item_type, price_gems=1, effects=effects)
        db_session.add(item)
        await db_session.flush()
        db_session.add(UserInventory(user_id=test_user.id, shop_item_id=item.id, is_active=active, expires_at=datetime.now(timezone.utc) + timedelta(days=days)))
    await db_session.commit()
    assert await ItemEffectsService(db_session).get_xp_multiplier(test_user.id) == expected


async def test_completion_keeps_fresh_xp_pass_and_perfect_quiz_pass(async_client: AsyncClient, db_session: AsyncSession, auth_headers: dict[str, str], test_user: User, test_lesson_attempt: LessonAttempt) -> None:
    definitions = [("paid-lesson", "lesson_complete", 1, 200), ("xp-after-paid", "xp_earned", 200, 0), ("level-after-paid", "numeric_level", 2, 0), ("perfect", "perfect_score", 1, 0), ("quiz", "quiz_complete", 1, 0)]
    achievements = [Achievement(slug=slug, name=slug, description=slug, condition_type=condition, condition_value=threshold, xp_reward=reward, gems_reward=0) for slug, condition, threshold, reward in definitions]
    db_session.add_all(achievements)
    test_lesson_attempt.score = 100
    test_lesson_attempt.xp_earned = 24
    await db_session.commit()
    response = await async_client.post(f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert set(response.json()["data"]["achievements_unlocked"]) == {str(achievement.id) for achievement in achievements}
    unlocked = (await db_session.execute(select(UserAchievement.achievement_id).where(UserAchievement.user_id == test_user.id))).scalars().all()
    assert set(unlocked) == {achievement.id for achievement in achievements}
    await db_session.refresh(test_user)
    assert test_user.total_xp == 224
    assert test_user.numeric_level >= 2


async def test_achievement_completion_aggregates_count_failed_quizzes(db_session: AsyncSession, test_user: User, test_course_with_units: Course) -> None:
    lessons = (await db_session.execute(select(Lesson).where(Lesson.course_id == test_course_with_units.id))).scalars().all()
    for lesson, passed, score in zip(lessons, (True, False, False), (100, 100, 30)):
        db_session.add(LessonCompletion(user_id=test_user.id, lesson_id=lesson.id, is_passed=passed, best_score=score))
    await db_session.flush()
    checker = AchievementCheckerService(db_session)
    stats = await checker._get_user_stats(test_user.id, ["lesson_complete", "perfect_score", "quiz_complete", "xp_earned", "numeric_level"])
    assert (stats["lessons_completed"], stats["perfect_scores"], stats["quiz_completed"]) == (1, 2, 3)
    missing = await checker._get_user_stats(uuid.uuid4(), ["xp_earned", "numeric_level"])
    assert missing["total_xp"] == missing["numeric_level"] == 0


@pytest.mark.parametrize("redis_down", [False, True])
async def test_reward_cache_deletes_user_keys_once_and_clears_fallback(monkeypatch: pytest.MonkeyPatch, redis_down: bool) -> None:
    from app.core import learner_view_cache

    user_id = uuid.uuid4()
    keys = [cache.build_cache_key(namespace, user_id=str(user_id)) for namespace in ("progress_me", "progress_xp", "progress_streak", "progress_weekly", "vocab_stats", "wallet", "challenges_daily")]
    for key in keys:
        cache._memory_cache.set(key, b'{"stale": true}', 60)
    redis = AsyncMock()
    if redis_down:
        redis.delete.side_effect = ConnectionError("offline")

    async def scan_iter(**kwargs: Any) -> Any:
        for key in []:
            yield key

    redis.scan_iter = scan_iter
    monkeypatch.setattr(cache, "_cache_disabled", lambda: False)
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=redis))
    bump = AsyncMock()
    monkeypatch.setattr(learner_view_cache, "bump_learner_views", bump)
    await invalidate_reward_caches(user_id)
    assert redis.delete.await_count == 1
    assert set(redis.delete.await_args.args) == set(keys)
    assert all(cache._memory_get(key) is None for key in keys)
    bump.assert_awaited_once_with(user_id)


async def test_delete_many_still_clears_local_when_cache_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = ["progress_me:disabled", "wallet:disabled"]
    for key in keys:
        cache._memory_cache.set(key, b'1', 60)
    monkeypatch.setattr(cache, "_cache_disabled", lambda: True)
    redis_get = AsyncMock()
    monkeypatch.setattr(cache.RedisClient, "get_instance", redis_get)
    await cache.delete_cached_many(keys)
    assert all(cache._memory_get(key) is None for key in keys)
    redis_get.assert_not_awaited()


async def test_achievement_account_projection_preserves_null_to_zero() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    user_id = uuid.uuid4()
    try:
        async with engine.begin() as connection:
            # Current schemas forbid NULL; a legacy row still follows the same fallback.
            await connection.exec_driver_sql("CREATE TABLE users (id CHAR(36) PRIMARY KEY, total_xp INTEGER, numeric_level INTEGER)")
            await connection.exec_driver_sql("INSERT INTO users (id, total_xp, numeric_level) VALUES (?, NULL, NULL)", (str(user_id),))
        async with async_sessionmaker(engine)() as db:
            stats = await AchievementCheckerService(db)._get_user_stats(user_id, ["xp_earned", "numeric_level"])
            assert stats == {"total_xp": 0, "numeric_level": 0}
    finally:
        await engine.dispose()


async def test_numeric_level_badge_uses_xp_not_stale_level_projection() -> None:
    from app.services.level_service import total_xp_for_level

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    not_reached, reached = uuid.uuid4(), uuid.uuid4()
    threshold = total_xp_for_level(25)
    try:
        async with engine.begin() as connection:
            await connection.exec_driver_sql(
                "CREATE TABLE users (id CHAR(36) PRIMARY KEY, total_xp INTEGER, numeric_level INTEGER)"
            )
            await connection.exec_driver_sql(
                "INSERT INTO users VALUES (?, ?, ?), (?, ?, ?)",
                (str(not_reached), threshold - 1, 99, str(reached), threshold, 1),
            )
        async with async_sessionmaker(engine)() as db:
            checker = AchievementCheckerService(db)
            badge = Achievement(condition_type="numeric_level", condition_value=25)
            low = await checker._get_user_stats(not_reached, ["numeric_level"])
            high = await checker._get_user_stats(reached, ["numeric_level"])
            assert low["numeric_level"] == 24
            assert high["numeric_level"] == 25
            assert not checker._evaluate_condition(badge, low)
            assert checker._evaluate_condition(badge, high)
    finally:
        await engine.dispose()


async def test_postgres_projection_compiles_guarded_jsonb_with_text_key() -> None:
    db = MagicMock(spec=AsyncSession)
    db.get_bind.return_value.dialect.name = "postgresql"
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    assert await playable_lesson_ids(db, uuid.uuid4()) == []
    db.execute.assert_awaited_once()
    statement = db.execute.await_args.args[0]
    compiled = statement.compile(dialect=asyncpg_dialect())
    sql = str(compiled)
    assert sql.split("FROM", 1)[0].strip() == "SELECT lessons.id"
    assert "CASE WHEN (jsonb_typeof(lessons.content ->" in sql
    assert "THEN jsonb_array_length(lessons.content ->" in sql
    assert "ELSE" in sql and "END" in sql
    assert "::VARCHAR" in sql
    assert "::JSONB" not in sql
    assert "exercises" in compiled.params.values()
    assert "ORDER BY units.order_index, units.id, lessons.order_index, lessons.id" in sql
