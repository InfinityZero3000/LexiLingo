"""Retry-After describes the binding rate-limit window, not a fixed minute."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.core import middleware as module
from app.core.middleware import RateLimitMiddleware, _STRICT_RATE_LIMITS
from app.core.redis import RedisClient


IP = "198.51.100.24"
COURSES = "/api/v1/courses"


class _Redis:
    """Only Redis is substituted; middleware counting and routing remain real."""
    def __init__(self):
        self.counts = defaultdict(int)
        self.expiries = {}

    def pipeline(self, transaction=True):
        return _Pipeline(self)

    async def expire(self, key, seconds):
        self.expiries[key] = seconds


class _Pipeline:
    def __init__(self, redis):
        self.redis = redis
        self.key = None

    def incr(self, key):
        self.key = key

    def ttl(self, key):
        assert key == self.key

    async def execute(self):
        self.redis.counts[self.key] += 1
        return [self.redis.counts[self.key], self.redis.expiries.get(self.key, -1)]


def _request(path=COURSES, method="GET"):
    return Request({
        "type": "http", "method": method, "path": path,
        "headers": [], "client": (IP, 12345), "query_string": b"",
    })


async def _next(request):
    return PlainTextResponse("ok")


async def _app(scope, receive, send):
    raise AssertionError("dispatch tests must use the explicit downstream handler")


@pytest.fixture
def clock(monkeypatch):
    now = datetime(2026, 12, 4, 12, 30, 15, 250000, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is not None else now.replace(tzinfo=None)

    monkeypatch.setattr(module, "datetime", FrozenDateTime)
    monkeypatch.setattr(module.time, "time", lambda: now.timestamp())
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    return now


def _connect(monkeypatch, redis):
    async def get_instance():
        return redis
    monkeypatch.setattr(RedisClient, "get_instance", get_instance)


def _assert_wait(response, seconds):
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) == seconds
    error = json.loads(response.body)["error"]
    assert error["code"] == "RATE_LIMITED"
    assert error["details"]["retry_after_seconds"] == seconds


async def test_distributed_hour_budget_waits_for_the_hour_not_sixty_seconds(clock, monkeypatch):
    redis = _Redis()
    redis.counts[f"rl:hr:{IP}:{int(clock.timestamp() // 3600)}"] = 2
    _connect(monkeypatch, redis)
    limiter = RateLimitMiddleware(_app, requests_per_minute=10, requests_per_hour=2)

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, 1785)
    assert response.headers["X-RateLimit-Remaining-Minute"] == "9"
    assert response.headers["X-RateLimit-Remaining-Hour"] == "0"
    assert response.headers["X-RateLimit-Limit-Hour"] == "2"


@pytest.mark.parametrize(("offset", "expected"), [(0, 60), (10.25, 50), (59.25, 1)])
async def test_distributed_minute_wait_rounds_up_to_the_actual_boundary(clock, monkeypatch, offset, expected):
    timestamp = clock.replace(second=0, microsecond=0).timestamp() + offset
    monkeypatch.setattr(module.time, "time", lambda: timestamp)
    redis = _Redis()
    redis.counts[f"rl:min:{IP}:{int(timestamp // 60)}"] = 1
    _connect(monkeypatch, redis)
    limiter = RateLimitMiddleware(_app, requests_per_minute=1, requests_per_hour=100)

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, expected)
    assert response.headers["X-RateLimit-Remaining-Minute"] == "0"
    assert response.headers["X-RateLimit-Remaining-Hour"] == "99"


async def test_both_exhausted_budgets_use_the_longer_hour_wait(clock, monkeypatch):
    redis = _Redis()
    redis.counts[f"rl:min:{IP}:{int(clock.timestamp() // 60)}"] = 1
    redis.counts[f"rl:hr:{IP}:{int(clock.timestamp() // 3600)}"] = 2
    _connect(monkeypatch, redis)
    limiter = RateLimitMiddleware(_app, requests_per_minute=1, requests_per_hour=2)

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, 1785)
    assert response.headers["X-RateLimit-Remaining-Minute"] == "0"
    assert response.headers["X-RateLimit-Remaining-Hour"] == "0"


async def test_strict_path_uses_the_minute_boundary_without_weakening_global_limits(clock, monkeypatch):
    redis = _Redis()
    path = "/api/v1/auth/login"
    strict_key = f"rl:strict:{IP}:{path}:{int(clock.timestamp() // 60)}"
    redis.counts[strict_key] = _STRICT_RATE_LIMITS[path]
    _connect(monkeypatch, redis)
    limiter = RateLimitMiddleware(_app, requests_per_minute=100, requests_per_hour=1000)

    response = await limiter.dispatch(_request(path, "POST"), _next)

    _assert_wait(response, 45)
    assert redis.counts[strict_key] == _STRICT_RATE_LIMITS[path] + 1
    assert response.headers["X-RateLimit-Remaining-Hour"] == "999"


async def test_memory_hour_budget_uses_oldest_remaining_sliding_entry(clock, monkeypatch):
    _connect(monkeypatch, None)
    limiter = RateLimitMiddleware(_app, requests_per_minute=10, requests_per_hour=2)
    limiter._mem_hour[IP] = [clock - timedelta(minutes=15), clock - timedelta(minutes=5)]

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, 2700)
    assert len(limiter._mem_hour[IP]) == 2  # Denied reads do not extend this window.
    assert limiter._mem_minute[IP] == []


async def test_memory_minute_prunes_expired_entries_and_rounds_fractional_wait_up(clock, monkeypatch):
    _connect(monkeypatch, None)
    limiter = RateLimitMiddleware(_app, requests_per_minute=2, requests_per_hour=100)
    limiter._mem_minute[IP] = [
        clock - timedelta(seconds=61),
        clock - timedelta(seconds=59.75),
        clock - timedelta(seconds=10),
    ]

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, 1)
    assert len(limiter._mem_minute[IP]) == 2


async def test_redis_outage_still_fails_closed_for_sensitive_routes(clock, monkeypatch):
    _connect(monkeypatch, None)
    limiter = RateLimitMiddleware(_app)

    response = await limiter.dispatch(_request("/api/v1/auth/login", "POST"), _next)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert json.loads(response.body)["error"]["details"]["retry_after_seconds"] == 5
    assert limiter._mem_minute == {}
    assert limiter._mem_hour == {}


async def test_allowed_requests_keep_existing_counter_and_budget_semantics(clock, monkeypatch):
    redis = _Redis()
    _connect(monkeypatch, redis)
    limiter = RateLimitMiddleware(_app, requests_per_minute=3, requests_per_hour=10)

    first = await limiter.dispatch(_request(), _next)
    second = await limiter.dispatch(_request(), _next)

    assert first.status_code == second.status_code == 200
    assert first.headers["X-RateLimit-Remaining-Minute"] == "2"
    assert second.headers["X-RateLimit-Remaining-Minute"] == "1"
    assert second.headers["X-RateLimit-Remaining-Hour"] == "8"
    assert "Retry-After" not in second.headers
    assert redis.counts[f"rl:min:{IP}:{int(clock.timestamp() // 60)}"] == 2
    assert redis.counts[f"rl:hr:{IP}:{int(clock.timestamp() // 3600)}"] == 2


async def test_public_app_cors_exposes_retry_and_hour_budget_only_to_allowed_origins():
    """Use the real outer middleware stack, including its CORS origin policy."""
    from httpx import ASGITransport, AsyncClient
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        allowed = await client.get("/", headers={"Origin": "https://www.lexilingo.me"})
        rejected = await client.get("/", headers={"Origin": "https://www.lexilingo.me.evil.test"})

    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == "https://www.lexilingo.me"
    exposed = {name.strip().lower() for name in allowed.headers["Access-Control-Expose-Headers"].split(",")}
    assert {"retry-after", "x-ratelimit-limit-hour", "x-ratelimit-remaining-hour"} <= exposed
    assert "Access-Control-Allow-Origin" not in rejected.headers


@pytest.mark.parametrize(("window", "prefix"), [(60, "min"), (3600, "hr")], ids=["minute", "hour"])
async def test_redis_await_crossing_boundary_does_not_impose_a_new_window(clock, monkeypatch, window, prefix):
    import asyncio

    boundary = (int(clock.timestamp() // window) + 1) * window
    now = [boundary - 0.1]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    redis = _Redis()
    original_key = f"rl:{prefix}:{IP}:{int(now[0] // window)}"
    next_window_key = f"rl:{prefix}:{IP}:{int(boundary // window)}"
    redis.counts[original_key] = 1

    async def delayed_connection():
        await asyncio.sleep(0)
        now[0] += 0.2
        return redis

    monkeypatch.setattr(RedisClient, "get_instance", delayed_connection)
    limiter = RateLimitMiddleware(
        _app,
        requests_per_minute=1 if window == 60 else 100,
        requests_per_hour=1 if window == 3600 else 100,
    )

    response = await limiter.dispatch(_request(), _next)

    _assert_wait(response, 1)
    assert redis.counts[original_key] == 2
    assert next_window_key not in redis.counts
