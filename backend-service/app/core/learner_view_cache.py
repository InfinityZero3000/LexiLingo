"""Redis-only, revisioned learner response caching."""

import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from app.core.cache import RedisClient
from app.core.single_flight import SingleFlight

logger = logging.getLogger(__name__)
_flights = SingleFlight()
_REVISION_TTL = 86400


async def bump_learner_views(user_id: UUID | str | None = None) -> None:
    try:
        redis = await RedisClient.get_instance()
        if redis is None:
            logger.warning("Learner view invalidation skipped: Redis unavailable")
            return
        key = f"lv:rev:{user_id}" if user_id is not None else "lv:rev:global"
        async with redis.pipeline(transaction=True) as pipeline:
            pipeline.incr(key)
            pipeline.expire(key, _REVISION_TTL)
            await pipeline.execute()
    except Exception:
        logger.warning("Learner view invalidation failed for %s", user_id, exc_info=True)


async def cached_learner_view(
    user_id: UUID | str,
    view: str,
    params: dict,
    ttl: int,
    build: Callable[[], Awaitable[Any]],
) -> Any:
    started = time.monotonic()
    if ttl <= 0:
        return await build()
    try:
        redis = await RedisClient.get_instance()
    except Exception:
        logger.warning("Learner view Redis connection failed", exc_info=True)
        return await build()
    if redis is None:
        return await build()
    try:
        revision_keys = [f"lv:rev:{user_id}", "lv:rev:global"]

        # Refresh existing counters atomically with the read: a response must
        # never outlive its revision and collide after the counter expires.
        async def revisions() -> list[Any]:
            async with redis.pipeline(transaction=True) as pipeline:
                pipeline.mget(revision_keys)
                for revision_key in revision_keys:
                    pipeline.expire(revision_key, _REVISION_TTL)
                result = await pipeline.execute()
            return result[0]

        revision = await revisions()
        canonical = json.dumps(params, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        counters = ":".join(str(int(value or 0)) for value in revision)
        key = f"lv:v1:{user_id}:{view}:{digest}:{counters}"
        cached = await redis.get(key)
        if cached is not None:
            body = json.loads(cached)
            if not isinstance(body, dict):
                raise ValueError("Invalid learner view body")
            return body
    except Exception:
        logger.warning("Learner view cache read failed", exc_info=True)
        return await build()

    async def produce() -> Any:
        body = await build()
        try:
            current_revision = await revisions()
            payload = json.dumps(body, allow_nan=False)
            remaining_ms = int((min(ttl, 5) - (time.monotonic() - started)) * 1000)
            if current_revision == revision and remaining_ms > 0:
                await redis.set(key, payload, px=remaining_ms)
        except Exception:
            logger.warning("Learner view cache write failed", exc_info=True)
        return body

    return await _flights.run(key, produce)
