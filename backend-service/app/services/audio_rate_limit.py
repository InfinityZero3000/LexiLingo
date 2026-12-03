"""Per-learner cap on speech synthesised for exercises and games."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict

from fastapi import HTTPException, status

from app.core.config import settings
from app.core.redis import RedisClient

_WINDOW_SECONDS = 60
_memory: dict[str, list[float]] = defaultdict(list)


async def enforce_tts_rate_limit(user_id: uuid.UUID) -> None:
    """429 once a learner passes TTS_RATE_LIMIT_PER_MINUTE; a no-op while the flag is off."""
    if not settings.TTS_RATE_LIMIT_ENABLED:
        return
    limit = settings.TTS_RATE_LIMIT_PER_MINUTE
    key = f"rl:tts:{user_id}"
    count: int | None = None
    redis = await RedisClient.get_instance()
    if redis is not None:
        try:
            count = int(await redis.incr(key))
            if count == 1:
                await redis.expire(key, _WINDOW_SECONDS)
        except Exception:
            count = None
    if count is None:
        now = time.monotonic()
        hits = [t for t in _memory[key] if now - t < _WINDOW_SECONDS]
        hits.append(now)
        _memory[key] = hits
        count = len(hits)
    if count > limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many audio requests; try again in a minute",
            headers={"Retry-After": str(_WINDOW_SECONDS)},
        )
