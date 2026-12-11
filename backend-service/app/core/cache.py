"""
Redis Response Cache

Utility functions for caching API responses in Redis.
Uses bounded process-local storage when Redis is unavailable.
"""

import asyncio
import hashlib
import json
import logging
import os
import time
from collections import OrderedDict
from typing import Any, Optional

from app.core.redis import RedisClient

logger = logging.getLogger(__name__)

_MIB = 1024 * 1024
_SOCIAL_LOCATION_PREFIX = "social_location:"


class _FallbackCache:
    """Bound retained JSON bytes independently of process RSS."""

    def __init__(self, *, max_entries: int, max_bytes: int, max_item_bytes: int):
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._max_item_bytes = max_item_bytes
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._bytes = 0
        self._evictions = 0

    def get(self, key: str) -> Optional[Any]:
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if expires_at <= time.monotonic():
            self.delete(key)
            return None
        self._entries.move_to_end(key)
        return json.loads(payload)

    def set(self, key: str, payload: bytes, ttl: int) -> None:
        now = time.monotonic()
        self.expire(now)
        self.delete(key)
        if len(payload) > min(self._max_bytes, self._max_item_bytes):
            return
        self._entries[key] = (now + max(ttl, 1), payload)
        self._bytes += len(payload)
        while len(self._entries) > self._max_entries or self._bytes > self._max_bytes:
            self.delete(next(iter(self._entries)))
            self._evictions += 1

    def delete(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._bytes -= len(entry[1])

    def expire(self, now: float) -> int:
        expired = [key for key, (expires_at, _) in self._entries.items() if expires_at <= now]
        for key in expired:
            self.delete(key)
        return len(expired)

    def invalidate(self, prefix: str) -> int:
        keys = [key for key in self._entries if key.startswith(prefix)]
        for key in keys:
            self.delete(key)
        return len(keys)

    def clear(self) -> None:
        self._entries.clear()
        self._bytes = 0
        self._evictions = 0

    def stats(self) -> tuple[int, int, int]:
        return len(self._entries), self._bytes, self._evictions


_memory_cache = _FallbackCache(max_entries=512, max_bytes=16 * _MIB, max_item_bytes=_MIB)
# Location sharing uses this fallback as state. A burst of proxy traffic must
# not displace locations while Redis is down.
_location_cache = _FallbackCache(max_entries=1024, max_bytes=_MIB, max_item_bytes=_MIB)


def _bucket(key: str) -> _FallbackCache:
    return _location_cache if key.startswith(_SOCIAL_LOCATION_PREFIX) else _memory_cache


async def sweep_fallback_caches() -> None:
    """Expire idle entries and emit cache totals once per active minute."""
    previous = ((0, 0, 0), (0, 0, 0))
    while True:
        await asyncio.sleep(60)
        now = time.monotonic()
        expired = _memory_cache.expire(now) + _location_cache.expire(now)
        current = (_memory_cache.stats(), _location_cache.stats())
        if expired or current != previous:
            logger.info(
                "RAM fallback (entries, JSON bytes, evictions): responses=%s locations=%s sweep_expired=%d",
                *current,
                expired,
            )
            previous = current


def _memory_get(key: str) -> Optional[Any]:
    return _bucket(key).get(key)


def _memory_delete(key: str) -> None:
    _bucket(key).delete(key)


def _cache_disabled() -> bool:
    """Disable cache in test runs to avoid cross-test state leakage."""
    if os.getenv("DISABLE_RESPONSE_CACHE") == "1":
        return True
    # Pytest sets this for each test item while executing.
    if os.getenv("PYTEST_CURRENT_TEST"):
        return True
    # Common test env convention.
    if os.getenv("APP_ENV", "").lower() == "test":
        return True
    return False

def _allow_cache_when_disabled(key: str) -> bool:
    """Allow select stateful keys in tests even when response-cache is disabled."""
    # Social location sharing relies on cache as source-of-truth for nearby users.
    return key.startswith(_SOCIAL_LOCATION_PREFIX)

def compute_cache_version(value: Any) -> str:
    """Compute a stable cache-version hash for any JSON-serializable payload."""
    raw = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def build_cache_key(prefix: str, **params) -> str:
    """Build a deterministic Redis key from prefix + keyword params."""
    safe = {k: str(v) for k, v in sorted(params.items()) if v is not None}
    raw = f"{prefix}:{json.dumps(safe, sort_keys=True)}"
    digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f"{prefix}:{digest}"


async def get_cached(key: str) -> Optional[Any]:
    """Get a cached value. Returns None on miss or error.

    With Redis up, a miss is a miss: the in-memory copy only exists from an
    earlier outage and may predate an invalidation.
    """
    if _cache_disabled() and not _allow_cache_when_disabled(key):
        return None

    redis = await RedisClient.get_instance()
    if redis is None:
        return _memory_get(key)
    try:
        data = await redis.get(key)
        # A successful Redis read is authoritative, including a miss after
        # another worker invalidated the key during recovery.
        _memory_delete(key)
        return json.loads(data) if data is not None else None
    except Exception as exc:
        logger.debug(f"Cache read error: {exc}")
        return _memory_get(key)


async def set_cached(key: str, value: Any, ttl: int = 60) -> None:
    """Store a value in Redis with TTL. Silently ignores errors."""
    if _cache_disabled() and not _allow_cache_when_disabled(key):
        return

    try:
        payload = json.dumps(value, default=str)
    except (TypeError, ValueError, RecursionError):
        _memory_delete(key)
        logger.debug("Cache value could not be serialized")
        return

    redis = await RedisClient.get_instance()
    if redis is not None:
        try:
            await redis.set(key, payload, ex=ttl)
            _memory_delete(key)
            return
        except Exception as exc:
            logger.debug(f"Cache write error: {exc}")
    _bucket(key).set(key, payload.encode("utf-8"), ttl)


async def delete_cached(key: str) -> None:
    """Delete a single cache entry by exact key, from memory and Redis."""
    _memory_delete(key)
    if _cache_disabled() and not _allow_cache_when_disabled(key):
        return

    redis = await RedisClient.get_instance()
    if redis is None:
        return
    try:
        await redis.delete(key)
    except Exception as exc:
        logger.debug(f"Cache delete error: {exc}")


async def delete_cached_many(keys: list[str]) -> None:
    """Delete exact cache keys from memory and Redis in one round trip."""
    for key in keys:
        _memory_delete(key)
    if _cache_disabled():
        keys = [key for key in keys if _allow_cache_when_disabled(key)]
    if not keys:
        return
    try:
        redis = await RedisClient.get_instance()
        if redis is not None:
            await redis.delete(*keys)
    except Exception as exc:
        logger.debug(f"Cache delete error: {exc}")


async def invalidate_cache(prefix: str) -> int:
    """
    Delete all cache keys matching a prefix, from memory and Redis.
    Returns the number of keys deleted.
    """
    memory_count = _memory_cache.invalidate(f"{prefix}:") + _location_cache.invalidate(f"{prefix}:")

    redis = await RedisClient.get_instance()
    if redis is None:
        return memory_count
    try:
        keys = []
        async for key in redis.scan_iter(match=f"{prefix}:*", count=200):
            keys.append(key)
        return await redis.delete(*keys) if keys else memory_count
    except Exception as exc:
        logger.debug(f"Cache invalidation error: {exc}")
        return memory_count
