"""Checks whether a user has an active premium entitlement.

A definite answer is remembered in Redis for a minute; an error or a non-200 never is.

Unlike LearnerStateClient this sits outside the TRACE-CAG hot path — it is
called once per chat message, not per reasoning step — so it skips the
circuit-breaker/bulkhead machinery and just fails open (treat as free tier)
on any error. A missed premium check costs one user a free-tier chat cap for
a moment; it must never block or fail a chat request. It does reuse one
pooled client rather than opening a new connection per call, since this runs
on every chat turn.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from api.core.config import settings

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 1.5
# A purchase can take this long to lift the free-tier cap; it is also the price of not asking backend every turn.
_CACHE_TTL_SECONDS = 60
# Redis is a shortcut here, never a dependency: past this the call goes through to backend.
_CACHE_TIMEOUT_SECONDS = 0.5

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)
    return _client


async def close_entitlement_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def _cache_get(key: str) -> bool | None:
    try:
        from api.core.redis_client import RedisClient

        async def read() -> str | None:
            return await (await RedisClient.get_instance()).get(key)

        raw = await asyncio.wait_for(read(), _CACHE_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.debug("entitlement cache read skipped: %s", exc)
        return None
    return {"1": True, "0": False}.get(raw)


async def _cache_set(key: str, active: bool) -> None:
    try:
        from api.core.redis_client import RedisClient

        async def write() -> None:
            await (await RedisClient.get_instance()).set(key, "1" if active else "0", ex=_CACHE_TTL_SECONDS)

        await asyncio.wait_for(write(), _CACHE_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.debug("entitlement cache write skipped: %s", exc)


async def _fetch_active(user_id: str, entitlement_id: str) -> bool | None:
    """None when backend gave no definite answer; only a definite one may be remembered."""
    try:
        response = await _get_client().get(
            f"{settings.LEARNER_STATE_API_URL}/entitlements/{user_id}",
            params={"entitlement_id": entitlement_id},
            headers={
                "X-LexiLingo-Service-Token": settings.LEARNER_STATE_INTERNAL_TOKEN,
                "X-LexiLingo-Audience": settings.LEARNER_STATE_INTERNAL_AUDIENCE,
            },
        )
        if response.status_code != 200:
            return None
        return bool(response.json().get("active"))
    except (httpx.HTTPError, ValueError):
        logger.warning("Entitlement check failed for user=%s; treating as free tier", user_id)
        return None


async def is_premium(user_id: str, *, entitlement_id: str = "premium") -> bool:
    if not settings.LEARNER_STATE_INTERNAL_TOKEN:
        return False
    key = f"entitlement:{entitlement_id}:{user_id}"
    cached = await _cache_get(key)
    if cached is not None:
        return cached
    active = await _fetch_active(user_id, entitlement_id)
    if active is None:
        return False
    await _cache_set(key, active)
    return active
