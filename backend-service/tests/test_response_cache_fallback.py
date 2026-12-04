"""Retention limits when Redis is absent or disconnects."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.core import cache
from app.core.redis import RedisClient
from app.main import app
from app.routes import books

MIB = 1024 * 1024


@pytest.fixture
def outage(monkeypatch):
    for bucket in (cache._memory_cache, cache._location_cache):
        bucket.clear()
    monkeypatch.setattr(cache, "_cache_disabled", lambda: False)
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=None))
    yield
    for bucket in (cache._memory_cache, cache._location_cache):
        bucket.clear()


async def test_count_eviction_uses_read_recency_and_keeps_location(outage):
    await cache.set_cached("social_location:learner", {"lat": 10})
    for index in range(512):
        await cache.set_cached(f"proxy:{index}", index)
    assert await cache.get_cached("proxy:0") == 0

    await cache.set_cached("proxy:new", "new")

    assert await cache.get_cached("proxy:1") is None
    assert await cache.get_cached("proxy:0") == 0
    assert await cache.get_cached("social_location:learner") == {"lat": 10}
    count, _, evictions = cache._memory_cache.stats()
    assert (count, evictions) == (512, 1)
    assert await cache.invalidate_cache("proxy") == 512
    assert cache._memory_cache.stats()[:2] == (0, 0)
    await cache.delete_cached("social_location:learner")
    assert cache._location_cache.stats()[:2] == (0, 0)


async def test_redis_operation_failure_caps_payload_bytes_and_replacements(outage, monkeypatch):
    redis = SimpleNamespace(
        get=AsyncMock(side_effect=ConnectionError),
        set=AsyncMock(side_effect=ConnectionError),
    )
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=redis))
    value = "x" * (MIB - 2)
    for index in range(17):
        await cache.set_cached(f"response:{index}", value)
    assert cache._memory_cache.stats() == (16, 16 * MIB, 1)
    assert await cache.get_cached("response:0") is None

    await cache.set_cached("response:16", value + "x")
    assert await cache.get_cached("response:16") is None
    assert cache._memory_cache.stats() == (15, 15 * MIB, 1)


async def test_invalidation_reports_local_removals_when_redis_has_no_match(outage, monkeypatch):
    await cache.set_cached("proxy:local", "fallback")

    async def scan_iter(**_kwargs):
        for key in ():
            yield key

    redis = SimpleNamespace(scan_iter=scan_iter)
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=redis))
    assert await cache.invalidate_cache("proxy") == 1
    assert cache._memory_cache.stats()[:2] == (0, 0)


async def test_write_and_periodic_sweep_expire_unread_entries(outage, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(cache, "time", SimpleNamespace(monotonic=lambda: clock.now))
    await cache.set_cached("first", "expired on write", ttl=1)
    clock.now = 1
    await cache.set_cached("second", "expired by sweep", ttl=1)
    assert cache._memory_cache.stats()[:2] == (1, len(b'"expired by sweep"'))
    await cache.set_cached("social_location:idle", {"lat": 10}, ttl=1)

    swept = asyncio.Event()

    async def advance_then_wait(delay):
        assert delay == 60
        if clock.now == 1:
            clock.now += delay
        else:
            swept.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(cache, "asyncio", SimpleNamespace(sleep=advance_then_wait))
    task = asyncio.create_task(cache.sweep_fallback_caches())
    try:
        await asyncio.wait_for(swept.wait(), timeout=2)
        assert cache._memory_cache.stats()[:2] == (0, 0)
        assert cache._location_cache.stats()[:2] == (0, 0)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.parametrize(
    ("kind", "path", "media"),
    [
        ("text", "pg1.txt", "text/plain; charset=utf-8"),
        ("image", "cover.jpg", "image/jpeg"),
    ],
)
async def test_large_proxy_payload_remains_available_during_redis_outage(
    outage, monkeypatch, kind, path, media
):
    body = b"x" * MIB
    fetch = AsyncMock(return_value=SimpleNamespace(
        status_code=200, content=body, headers={"content-type": media}
    ))
    monkeypatch.setattr(books, "_get_with_mirror", fetch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(2):
            response = await client.get(
                f"/api/v1/books/proxy/{kind}",
                params={"url": f"https://www.gutenberg.org/cache/epub/1/{path}"},
            )
            assert response.status_code == 200
            assert response.content == body
    assert fetch.await_count == 2
    assert cache._memory_cache.stats()[:2] == (0, 0)


@pytest.mark.parametrize("redis_payload", [None, '{"version": 2}'])
async def test_redis_recovery_does_not_resurrect_an_earlier_outage_value(
    outage, monkeypatch, redis_payload
):
    key = "profile:learner-a"
    await cache.set_cached(key, {"version": 1})
    redis = SimpleNamespace(get=AsyncMock(return_value=redis_payload))
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=redis))
    expected = None if redis_payload is None else {"version": 2}
    assert await cache.get_cached(key) == expected

    # A successful read supersedes the local copy, including when another
    # worker invalidated the key. A later outage must not revive the old value.
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=None))
    assert await cache.get_cached(key) is None


async def test_successful_redis_write_removes_old_outage_value(outage, monkeypatch):
    key = "profile:learner-a"
    await cache.set_cached(key, {"version": 1})
    redis = SimpleNamespace(set=AsyncMock())
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=redis))
    await cache.set_cached(key, {"version": 2})
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=None))
    assert await cache.get_cached(key) is None


async def test_cached_values_do_not_share_mutable_state_with_callers(outage):
    original = {"items": [{"title": "Original"}]}
    await cache.set_cached("book:one", original)
    original["items"][0]["title"] = "Changed after storing"
    first = await cache.get_cached("book:one")
    assert first == {"items": [{"title": "Original"}]}
    first["items"][0]["title"] = "Changed after reading"
    assert await cache.get_cached("book:one") == {"items": [{"title": "Original"}]}


async def test_unserializable_replacement_cannot_leave_stale_value(outage):
    await cache.set_cached("profile:learner-a", {"version": 1})
    circular = []
    circular.append(circular)
    await cache.set_cached("profile:learner-a", circular)
    assert await cache.get_cached("profile:learner-a") is None


async def test_deleting_one_location_keeps_other_learners_state(outage):
    await cache.set_cached("social_location:learner-a", {"lat": 10})
    await cache.set_cached("social_location:learner-b", {"lat": 20})
    await cache.set_cached("profile:learner-b", {"level": "B1"})
    await cache.delete_cached("social_location:learner-a")
    assert await cache.get_cached("social_location:learner-a") is None
    assert await cache.get_cached("social_location:learner-b") == {"lat": 20}
    assert await cache.get_cached("profile:learner-b") == {"level": "B1"}


async def test_application_shutdown_cancels_and_awaits_cache_sweeper(monkeypatch):
    import importlib
    from unittest.mock import Mock

    main = importlib.import_module("app.main")
    schema_drift = importlib.import_module("app.services.schema_drift")
    started, stopped = asyncio.Event(), asyncio.Event()
    tasks = []

    async def sweep_until_cancelled():
        tasks.append(asyncio.current_task())
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    # External startup boundaries only; no mocked SQLAlchemy session.
    monkeypatch.setattr(schema_drift, "check_schema_drift", AsyncMock(return_value={"issues": []}))
    monkeypatch.setattr(RedisClient, "connect", AsyncMock())
    monkeypatch.setattr(RedisClient, "close", AsyncMock())
    monkeypatch.setattr(main.AIServiceClient, "start", Mock())
    monkeypatch.setattr(main.AIServiceClient, "close", AsyncMock())
    monkeypatch.setattr(main, "close_db", AsyncMock())
    monkeypatch.setattr(main.settings, "LEARNER_STATE_ENABLED", False)
    monkeypatch.setattr(app, "openapi", lambda: {})
    monkeypatch.setattr(main, "sweep_fallback_caches", sweep_until_cancelled)
    async with main.lifespan(app):
        await asyncio.wait_for(started.wait(), timeout=1)
        assert not stopped.is_set()
    assert stopped.is_set()
    assert len(tasks) == 1
    assert tasks[0].done()
    assert tasks[0].cancelled()
    main.AIServiceClient.close.assert_awaited_once()
    main.close_db.assert_awaited_once()
