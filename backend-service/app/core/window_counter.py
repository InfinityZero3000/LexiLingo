"""Count events per key in a fixed window: Redis, or this process's memory while Redis is away."""

from __future__ import annotations

import time

from app.core.redis import RedisClient

_MEMORY_KEYS = 10_000
_memory: dict[str, tuple[float, int]] = {}


async def count_in_window(key: str, window_seconds: int) -> int:
    """Add one event and return how many the window now holds."""
    redis = await RedisClient.get_instance()
    if redis is not None:
        try:
            # Created with its expiry, so a crash between two calls cannot leave a counter that never resets.
            await redis.set(key, 0, ex=window_seconds, nx=True)
            return int(await redis.incr(key))
        except Exception:
            pass
    now = time.monotonic()
    if len(_memory) > _MEMORY_KEYS:
        for old in [k for k, (ends, _) in _memory.items() if ends <= now]:
            del _memory[old]
    ends, count = _memory.get(key, (0.0, 0))
    if ends <= now:
        ends, count = now + window_seconds, 0
    _memory[key] = (ends, count + 1)
    return count + 1
