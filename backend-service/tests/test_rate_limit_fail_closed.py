"""Sensitive routes must fail closed (503) when the distributed rate
limiter is unreachable, instead of silently degrading to a per-process
in-memory counter that N worker replicas would each apply independently.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.requests import Request

from app.core.middleware import (
    RateLimitMiddleware,
    _is_sensitive_route,
    _RedisUnavailable,
)


def test_is_sensitive_route_exact_matches():
    assert _is_sensitive_route("POST", "/api/v1/auth/login")
    assert _is_sensitive_route("POST", "/api/v1/auth/resend-verification")
    assert _is_sensitive_route("POST", "/api/v1/xp/award")
    assert not _is_sensitive_route("GET", "/api/v1/auth/login")
    assert not _is_sensitive_route("POST", "/api/v1/courses")


def test_is_sensitive_route_prefix_matches():
    assert _is_sensitive_route("POST", "/api/v1/challenges/daily/abc123/claim")
    assert _is_sensitive_route("GET", "/api/v1/integrations/courses")
    assert not _is_sensitive_route("GET", "/api/v1/challenges/daily/abc123/claim")


def _make_request(method: str, path: str) -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "client": ("1.2.3.4", 12345),
        "query_string": b"",
    }
    return Request(scope)


async def _call_next(request):
    from starlette.responses import PlainTextResponse
    return PlainTextResponse("ok")


@pytest.mark.asyncio
async def test_redis_check_and_increment_raises_instead_of_failing_open():
    """A pipeline error must be visible to the caller, not swallowed as 'allowed'."""
    middleware = RateLimitMiddleware(app=AsyncMock())
    broken_redis = MagicMock()
    broken_pipe = MagicMock()
    broken_pipe.incr = MagicMock()
    broken_pipe.ttl = MagicMock()
    broken_pipe.execute = AsyncMock(side_effect=ConnectionError("redis down"))
    broken_redis.pipeline.return_value = broken_pipe

    with pytest.raises(_RedisUnavailable):
        await middleware._redis_check_and_increment(broken_redis, "k", 10, 60)


@pytest.mark.asyncio
async def test_sensitive_route_fails_closed_when_redis_unavailable():
    middleware = RateLimitMiddleware(app=AsyncMock())
    middleware.__class__._testing = False
    try:
        request = _make_request("POST", "/api/v1/auth/login")
        with patch("app.core.redis.RedisClient.get_instance", AsyncMock(return_value=None)):
            response = await middleware.dispatch(request, _call_next)
        assert response.status_code == 503
        assert response.headers.get("Retry-After") is not None
    finally:
        middleware.__class__._testing = True


@pytest.mark.asyncio
async def test_ordinary_route_falls_back_to_memory_when_redis_unavailable():
    middleware = RateLimitMiddleware(app=AsyncMock())
    middleware.__class__._testing = False
    try:
        request = _make_request("GET", "/api/v1/courses")
        with patch("app.core.redis.RedisClient.get_instance", AsyncMock(return_value=None)):
            response = await middleware.dispatch(request, _call_next)
        assert response.status_code == 200
    finally:
        middleware.__class__._testing = True


if __name__ == "__main__":
    import asyncio

    test_is_sensitive_route_exact_matches()
    test_is_sensitive_route_prefix_matches()
    asyncio.run(test_redis_check_and_increment_raises_instead_of_failing_open())
    asyncio.run(test_sensitive_route_fails_closed_when_redis_unavailable())
    asyncio.run(test_ordinary_route_falls_back_to_memory_when_redis_unavailable())
    print("All rate-limit fail-closed self-checks passed.")


@pytest.mark.asyncio
async def test_email_images_are_never_rate_limited(monkeypatch):
    """Mail clients' image proxies share IPs across every recipient."""
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    middleware = RateLimitMiddleware(app=AsyncMock(), requests_per_minute=1, requests_per_hour=1)
    check = AsyncMock(return_value=(False, 0, 0))
    monkeypatch.setattr(middleware, "_check_redis", check)

    for _ in range(3):
        response = await middleware.dispatch(_make_request("GET", "/email-assets/hero.jpg"), _call_next)
        assert response.status_code == 200
    check.assert_not_awaited()


@pytest.mark.asyncio
async def test_learner_state_reads_from_ai_service_are_not_rate_limited(monkeypatch):
    """Every learner's chat turn arrives from the one ai-service IP."""
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    middleware = RateLimitMiddleware(app=AsyncMock(), requests_per_minute=1, requests_per_hour=1)
    check = AsyncMock(return_value=(False, 0, 0))
    monkeypatch.setattr(middleware, "_check_redis", check)

    for path in ("/api/v1/internal/learner-state/batch-get", "/api/v1/internal/learner-state/observations:batch"):
        response = await middleware.dispatch(_make_request("POST", path), _call_next)
        assert response.status_code == 200
    check.assert_not_awaited()


@pytest.mark.asyncio
async def test_other_internal_routes_stay_rate_limited(monkeypatch):
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    middleware = RateLimitMiddleware(app=AsyncMock(), requests_per_minute=1, requests_per_hour=1)
    monkeypatch.setattr(middleware, "_check_redis", AsyncMock(return_value=(False, 0, 0)))

    response = await middleware.dispatch(_make_request("POST", "/api/v1/internal/other"), _call_next)
    assert response.status_code == 429


@pytest.mark.asyncio
async def test_allowlisted_ip_skips_global_limit_but_not_sensitive_routes(monkeypatch):
    """The load-test generator is exempt from the global quota, never from login limits."""
    from app.core.config import settings

    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    monkeypatch.setattr(settings, "RATE_LIMIT_ALLOWLIST", "testclient, 10.9.9.9")
    middleware = RateLimitMiddleware(app=AsyncMock(), requests_per_minute=1, requests_per_hour=1)
    check = AsyncMock(return_value=(False, 0, 0))
    monkeypatch.setattr(middleware, "_check_redis", check)
    monkeypatch.setattr(RateLimitMiddleware, "_client_ip", staticmethod(lambda request: "10.9.9.9"))

    ordinary = await middleware.dispatch(_make_request("GET", "/api/v1/courses"), _call_next)
    assert ordinary.status_code == 200
    check.assert_not_awaited()

    sensitive = await middleware.dispatch(_make_request("POST", "/api/v1/auth/login"), _call_next)
    assert sensitive.status_code == 429
    check.assert_awaited_once()
