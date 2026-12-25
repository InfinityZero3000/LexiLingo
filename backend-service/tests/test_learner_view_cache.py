"""Learner responses stay isolated and revisioned without a RAM fallback."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.core import cache
from app.core.learner_view_cache import bump_learner_views, cached_learner_view


class FakeRedis:
    def __init__(self) -> None:
        self.now = 0.0
        self.values: dict[str, Any] = {}
        self.deadlines: dict[str, float] = {}
        self.fail: str | None = None
        self.writes: list[tuple[str, int]] = []

    def read(self, key: str) -> Any:
        if key in self.deadlines and self.deadlines[key] <= self.now:
            self.values.pop(key, None)
            self.deadlines.pop(key, None)
        return self.values.get(key)

    def pipeline(self, transaction: bool = True) -> "FakePipeline":
        return FakePipeline(self)

    async def get(self, key: str) -> Any:
        if self.fail == "get":
            raise ConnectionError("Redis read unavailable")
        return self.read(key)

    async def set(self, key: str, value: Any, *, px: int) -> None:
        if self.fail == "set":
            raise ConnectionError("Redis write unavailable")
        self.values[key] = value
        self.deadlines[key] = self.now + px / 1000
        self.writes.append((key, px))


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.commands: list[tuple[str, Any]] = []

    async def __aenter__(self) -> "FakePipeline":
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    def mget(self, keys: list[str]) -> "FakePipeline":
        self.commands.append(("mget", keys))
        return self

    def incr(self, key: str) -> "FakePipeline":
        self.commands.append(("incr", key))
        return self

    def expire(self, key: str, seconds: int) -> "FakePipeline":
        self.commands.append(("expire", (key, seconds)))
        return self

    async def execute(self) -> list[Any]:
        if self.redis.fail == "pipeline":
            raise ConnectionError("Redis revision unavailable")
        results: list[Any] = []
        for command, value in self.commands:
            if command == "mget":
                results.append([self.redis.read(key) for key in value])
            elif command == "incr":
                counter = int(self.redis.read(value) or 0) + 1
                self.redis.values[value] = str(counter)
                results.append(counter)
            elif command == "expire":
                key, seconds = value
                exists = self.redis.read(key) is not None
                if exists:
                    self.redis.deadlines[key] = self.redis.now + seconds
                results.append(exists)
        return results


@pytest.fixture
def redis_cache(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    redis = FakeRedis()
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=redis))
    return redis


async def test_hit_is_identical_and_params_are_canonical(redis_cache: FakeRedis) -> None:
    build = AsyncMock(return_value={"data": [{"course": "one", "progress": 25.0}], "total": 1})
    first = await cached_learner_view("one", "courses", {"page": 1, "size": 20}, 5, build)
    second = await cached_learner_view("one", "courses", {"size": 20, "page": 1}, 5, build)
    assert first == second
    assert build.await_count == 1
    assert len(redis_cache.writes) == 1
    assert 0 < redis_cache.writes[0][1] <= 5000


async def test_user_page_and_view_are_separate(redis_cache: FakeRedis) -> None:
    build = AsyncMock(side_effect=[{"value": i} for i in range(4)])
    results = [
        await cached_learner_view("one", "courses", {"page": 1}, 5, build),
        await cached_learner_view("two", "courses", {"page": 1}, 5, build),
        await cached_learner_view("one", "courses", {"page": 2}, 5, build),
        await cached_learner_view("one", "banners", {"page": 1}, 5, build),
    ]
    assert results == [{"value": i} for i in range(4)]
    assert await cached_learner_view("one", "courses", {"page": 1}, 5, build) == results[0]
    assert build.await_count == 4


@pytest.mark.parametrize("global_bump", [False, True])
async def test_bump_invalidates(redis_cache: FakeRedis, global_bump: bool) -> None:
    build = AsyncMock(side_effect=[{"version": 1}, {"version": 2}])
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"version": 1}
    await bump_learner_views(None if global_bump else "one")
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"version": 2}
    revision = "lv:rev:global" if global_bump else "lv:rev:one"
    assert redis_cache.read(revision) == "1"
    assert redis_cache.deadlines[revision] == 86400


async def test_user_bump_preserves_other_users_entry(redis_cache: FakeRedis) -> None:
    build = AsyncMock(return_value={"value": "two"})
    await cached_learner_view("two", "courses", {}, 5, build)
    await bump_learner_views("one")
    await cached_learner_view("two", "courses", {}, 5, build)
    assert build.await_count == 1


@pytest.mark.parametrize("failure", ["none", "connect", "get", "set", "pipeline"])
async def test_cache_failure_builds_once(
    redis_cache: FakeRedis, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    if failure == "none":
        monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=None))
    elif failure == "connect":
        monkeypatch.setattr(
            cache.RedisClient, "get_instance", AsyncMock(side_effect=ConnectionError("offline"))
        )
    else:
        redis_cache.fail = failure
    build = AsyncMock(return_value={"data": "fresh"})
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"data": "fresh"}
    assert build.await_count == 1


async def test_unavailable_redis_never_reuses_a_local_response(
    redis_cache: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = AsyncMock(side_effect=[{"value": 1}, {"value": 2}, {"value": 3}])
    await cached_learner_view("one", "courses", {}, 5, build)
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=None))
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"value": 2}
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"value": 3}


async def test_build_exception_is_not_retried(redis_cache: FakeRedis) -> None:
    build = AsyncMock(side_effect=ValueError("database failure"))
    with pytest.raises(ValueError, match="database failure"):
        await cached_learner_view("one", "courses", {}, 5, build)
    assert build.await_count == 1


async def test_identical_misses_build_once(redis_cache: FakeRedis) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def build() -> dict:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return {"data": "one"}

    requests = [
        asyncio.create_task(cached_learner_view("one", "courses", {}, 5, build)) for _ in range(3)
    ]
    await entered.wait()
    await asyncio.sleep(0)
    release.set()
    assert await asyncio.gather(*requests) == [{"data": "one"}] * 3
    assert calls == 1


async def test_revision_bump_during_build_never_stores_old_body(redis_cache: FakeRedis) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    async def old_build() -> dict:
        entered.set()
        await release.wait()
        return {"data": "old"}

    old_request = asyncio.create_task(cached_learner_view("one", "courses", {}, 5, old_build))
    await entered.wait()
    await bump_learner_views("one")
    fresh_build = AsyncMock(return_value={"data": "fresh"})
    assert await cached_learner_view("one", "courses", {}, 5, fresh_build) == {"data": "fresh"}
    release.set()
    assert await old_request == {"data": "old"}
    assert len(redis_cache.writes) == 1
    assert await cached_learner_view("one", "courses", {}, 5, fresh_build) == {"data": "fresh"}
    assert fresh_build.await_count == 1


async def test_ttl_expires(redis_cache: FakeRedis) -> None:
    build = AsyncMock(side_effect=[{"version": 1}, {"version": 2}])
    await cached_learner_view("one", "courses", {}, 5, build)
    redis_cache.now += 5
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"version": 2}


async def test_revision_cannot_expire_while_response_lives(redis_cache: FakeRedis) -> None:
    await bump_learner_views("one")
    redis_cache.now = 86399
    build = AsyncMock(side_effect=[{"version": 1}, {"version": 2}])
    await cached_learner_view("one", "courses", {}, 5, build)
    redis_cache.now += 2
    assert redis_cache.read("lv:rev:one") == "1"
    await bump_learner_views("one")
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"version": 2}


@pytest.mark.parametrize("failure", ["none", "pipeline", "connect"])
async def test_bump_failure_is_best_effort(
    redis_cache: FakeRedis, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    if failure == "none":
        monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=None))
    elif failure == "connect":
        monkeypatch.setattr(
            cache.RedisClient, "get_instance", AsyncMock(side_effect=ConnectionError("offline"))
        )
    else:
        redis_cache.fail = failure
    await bump_learner_views("one")


async def test_slow_postbuild_revision_check_cannot_extend_ttl(
    redis_cache: FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.core import learner_view_cache

    elapsed = [0.0]
    original = FakePipeline.execute
    revision_reads = 0

    async def delayed_execute(pipeline: FakePipeline) -> list[Any]:
        nonlocal revision_reads
        revision_reads += 1
        if revision_reads == 2:
            elapsed[0] = 6.0
        return await original(pipeline)

    monkeypatch.setattr(FakePipeline, "execute", delayed_execute)
    monkeypatch.setattr(learner_view_cache, "time", SimpleNamespace(monotonic=lambda: elapsed[0]))
    build = AsyncMock(return_value={"data": "fresh"})
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"data": "fresh"}
    assert redis_cache.writes == []


async def test_reward_write_invalidates_learner_view(
    redis_cache: FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import xp_service

    scan = AsyncMock()
    monkeypatch.setattr(xp_service, "invalidate_cache", scan)
    monkeypatch.setattr(xp_service, "delete_cached_many", AsyncMock())
    build = AsyncMock(side_effect=[{"progress": 0}, {"progress": 50}])
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"progress": 0}
    await xp_service.invalidate_reward_caches("one")
    assert await cached_learner_view("one", "courses", {}, 5, build) == {"progress": 50}
    scan.assert_not_awaited()  # it walks every key in Redis: only an admin batch may
