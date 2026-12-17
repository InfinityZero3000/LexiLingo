"""/progress/weekly is cached per learner; admin course writes clear the public course list."""

from unittest.mock import AsyncMock

import pytest

from app.core import cache

WEEKLY = "/api/v1/progress/weekly"


@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    cache._memory_cache.clear()
    monkeypatch.setattr(cache, "_cache_disabled", lambda: False)
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=None))
    yield
    cache._memory_cache.clear()


@pytest.mark.asyncio
async def test_weekly_second_read_is_served_from_cache(async_client, auth_headers, db_session):
    from sqlalchemy import event

    statements: list[str] = []
    engine = db_session.bind.sync_engine
    listener = lambda _c, _cur, stmt, *_r: statements.append(stmt)
    event.listen(engine, "before_cursor_execute", listener)
    try:
        first = await async_client.get(WEEKLY, headers=auth_headers)
        after_first = len([s for s in statements if "daily_activities" in s])
        second = await async_client.get(WEEKLY, headers=auth_headers)
        after_second = len([s for s in statements if "daily_activities" in s])
    finally:
        event.remove(engine, "before_cursor_execute", listener)

    assert first.status_code == second.status_code == 200
    assert after_first >= 1 and after_second == after_first
    assert first.json()["data"] == second.json()["data"]


@pytest.mark.asyncio
async def test_weekly_cache_from_another_day_is_ignored(async_client, auth_headers, test_user):
    key = cache.build_cache_key("progress_weekly", user_id=str(test_user.id))
    await cache.set_cached(key, {"week_end": "2000-01-01", "total_xp": 999})

    body = (await async_client.get(WEEKLY, headers=auth_headers)).json()["data"]

    assert body["week_end"] != "2000-01-01" and body["total_xp"] != 999


@pytest.mark.asyncio
async def test_admin_course_writes_clear_the_public_course_cache():
    from app.routes.admin_courses import invalidate_course_caches

    await cache.set_cached(cache.build_cache_key("courses", page=1), {"items": [], "total": 0})
    await cache.set_cached(cache.build_cache_key("categories", all=1), [1])

    await invalidate_course_caches()

    assert await cache.get_cached(cache.build_cache_key("courses", page=1)) is None
    assert await cache.get_cached(cache.build_cache_key("categories", all=1)) is None


@pytest.mark.asyncio
async def test_a_reward_write_drops_the_cached_week(test_user):
    from app.services.xp_service import invalidate_reward_caches

    key = cache.build_cache_key("progress_weekly", user_id=str(test_user.id))
    await cache.set_cached(key, {"week_end": "2099-01-01"})

    await invalidate_reward_caches(test_user.id)

    assert await cache.get_cached(key) is None


@pytest.mark.asyncio
async def test_a_streak_update_drops_the_cached_week(test_user, db_session):
    from app.services.streak_service import update_user_streak

    key = cache.build_cache_key("progress_weekly", user_id=str(test_user.id))
    await cache.set_cached(key, {"week_end": "2099-01-01"})

    await update_user_streak(db_session, test_user.id)

    assert await cache.get_cached(key) is None
