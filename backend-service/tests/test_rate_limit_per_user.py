"""Learners behind one IP get their own budget; a forged token falls back to the IP."""

from datetime import timedelta

import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.core.middleware import RateLimitMiddleware
from app.core.redis import RedisClient
from app.core.security import create_access_token
from tests.test_rate_limit_retry_after import IP, _Redis


def _request(token=None, path="/api/v1/courses", method="GET"):
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request({
        "type": "http", "method": method, "path": path,
        "headers": headers, "client": (IP, 12345), "query_string": b"",
    })


async def _next(request):
    return PlainTextResponse("ok")


async def _app(scope, receive, send):
    raise AssertionError("dispatch tests must use the explicit downstream handler")


@pytest.fixture
def limiter(monkeypatch):
    redis = _Redis()

    async def get_instance():
        return redis

    monkeypatch.setattr(RedisClient, "get_instance", get_instance)
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    return RateLimitMiddleware(_app, requests_per_minute=3, requests_per_hour=1000)


def _token(user):
    return create_access_token({"sub": user, "role": "user"}, timedelta(minutes=5))


def _refresh(user):
    from app.core.security import create_refresh_token

    return create_refresh_token({"sub": user})


async def test_two_learners_on_one_ip_do_not_share_a_budget(limiter):
    alice, bob = _token("alice"), _token("bob")
    for _ in range(3):
        assert (await limiter.dispatch(_request(alice), _next)).status_code == 200
    assert (await limiter.dispatch(_request(alice), _next)).status_code == 429
    assert (await limiter.dispatch(_request(bob), _next)).status_code == 200


async def test_anonymous_requests_still_share_the_ip_budget(limiter):
    for _ in range(3):
        assert (await limiter.dispatch(_request(), _next)).status_code == 200
    assert (await limiter.dispatch(_request(), _next)).status_code == 429


async def test_forged_token_cannot_mint_a_fresh_budget(limiter):
    for i in range(3):
        forged = f"x.{i}.y"
        assert (await limiter.dispatch(_request(forged), _next)).status_code == 200
    assert (await limiter.dispatch(_request("another.bad.token"), _next)).status_code == 429


async def test_purpose_tokens_are_not_learner_identities(limiter):
    from app.core.security import create_verification_token

    for _ in range(3):
        token = create_verification_token({"sub": "alice", "purpose": "email_verify"})
        assert (await limiter.dispatch(_request(token), _next)).status_code == 200
    token = create_verification_token({"sub": "alice", "purpose": "email_verify"})
    assert (await limiter.dispatch(_request(token), _next)).status_code == 429


async def test_login_stays_on_the_ip_even_with_a_valid_token(limiter):
    alice, bob = _token("alice"), _token("bob")
    path = "/api/v1/auth/login"
    for t in (alice, bob, alice):
        assert (await limiter.dispatch(_request(t, path, "POST"), _next)).status_code == 200
    assert (await limiter.dispatch(_request(bob, path, "POST"), _next)).status_code == 429


async def test_refresh_tokens_do_not_mint_user_budgets(limiter):
    for i in range(3):
        assert (await limiter.dispatch(_request(_refresh(f"u{i}")), _next)).status_code == 200
    assert (await limiter.dispatch(_request(_refresh("u9")), _next)).status_code == 429


def test_memory_fallback_forgets_idle_users():
    from datetime import datetime, timezone

    limiter = RateLimitMiddleware(_app, requests_per_minute=5, requests_per_hour=100)
    for i in range(50):
        limiter._check_memory(f"u:{i}", "/api/v1/courses")
    assert len(limiter._mem_minute) == 50
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    limiter._sweep_memory(later, later - timedelta(hours=1))
    assert not limiter._mem_minute and not limiter._mem_hour
