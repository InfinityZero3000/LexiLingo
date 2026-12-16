"""Atomic replay and owner-bound leases for both Lexi chat transports."""

import json
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException
from redis.exceptions import RedisError

from api.core.config import settings

logger = logging.getLogger(__name__)

# One key transitions absent -> leased -> completed. Existing completed entries
# keep their wire format. All scripts use one key, including on Redis Cluster.
_READ_OR_CLAIM = """
local value = redis.call('GET', KEYS[1])
if value then return value end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return nil
"""
_RENEW = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
return redis.call('EXPIRE', KEYS[1], ARGV[2])
"""
_FINISH = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
if not ARGV[2] then return redis.call('DEL', KEYS[1]) end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""


@dataclass(frozen=True)
class IdempotencyClaim:
    key: str
    request_hash: str
    lease: str
    redis: Any


class LexiIdempotencyStore:
    _TTL_SECONDS = 24 * 60 * 60
    _LEASE_SECONDS = 120
    _MEMORY_LIMIT = 2048

    def __init__(self):
        self._mem: dict[str, tuple[float, str]] = {}

    async def _redis(self):
        try:
            from api.core.redis_client import get_redis
            return await get_redis()
        except Exception as exc:
            # A worker-local lease cannot fence a second production worker.
            if settings.ENVIRONMENT == "production":
                raise HTTPException(status_code=503, detail="Chat replay service unavailable") from exc
            return None

    async def replay_or_claim(
        self, *, user_id: str, session_id: str, idempotency_key: str, request_hash: str
    ) -> IdempotencyClaim | dict[str, Any]:
        key = f"lexi:idempotency:{user_id}:{session_id}:{idempotency_key}"
        lease = json.dumps({"owner": uuid4().hex, "request_hash": request_hash})
        r = await self._redis()
        if r is not None:
            try:
                raw = await r.eval(_READ_OR_CLAIM, 1, key, lease, self._LEASE_SECONDS)
            except RedisError as exc:
                raise HTTPException(status_code=503, detail="Chat replay service unavailable") from exc
        else:
            # No await between read and claim on the worker's event loop.
            now = monotonic()
            for stale in [k for k, (deadline, _) in self._mem.items() if deadline <= now]:
                del self._mem[stale]
            _, raw = self._mem.get(key, (0, None))
            if raw is None:
                if len(self._mem) >= self._MEMORY_LIMIT:
                    # Evicting a live key would silently allow a duplicate turn.
                    raise HTTPException(status_code=503, detail="Chat replay cache at capacity")
                self._mem[key] = (now + self._LEASE_SECONDS, lease)

        if raw is None:
            return IdempotencyClaim(key, request_hash, lease, r)
        data = json.loads(raw)
        if data.get("request_hash") != request_hash:
            raise HTTPException(status_code=409, detail="Idempotency key reused with different payload")
        if "response" not in data:
            raise HTTPException(status_code=409, detail="This message is still being answered")
        return data["response"]

    async def renew(self, claim: IdempotencyClaim) -> bool:
        """Fence a slow generator immediately before it starts persistence."""
        if claim.redis is not None:
            try:
                return bool(await claim.redis.eval(_RENEW, 1, claim.key, claim.lease, self._LEASE_SECONDS))
            except RedisError as exc:
                raise HTTPException(status_code=503, detail="Chat replay service unavailable") from exc
        deadline, owner = self._mem.get(claim.key, (0, None))
        if owner != claim.lease or deadline <= monotonic():
            return False
        self._mem[claim.key] = (monotonic() + self._LEASE_SECONDS, claim.lease)
        return True

    async def finish(self, claim: IdempotencyClaim, response: dict[str, Any] | None = None) -> bool:
        """Publish an answer or release an abandoned claim, only while still owner."""
        raw = None
        if response is not None:
            raw = json.dumps({"request_hash": claim.request_hash, "response": response})
        # Stick to the backend on which this lease was acquired.
        if claim.redis is not None:
            args = (raw, self._TTL_SECONDS) if raw is not None else ()
            try:
                return bool(await claim.redis.eval(_FINISH, 1, claim.key, claim.lease, *args))
            except RedisError as exc:
                if response is not None:
                    raise HTTPException(status_code=503, detail="Chat replay service unavailable") from exc
                # Release runs in finally. Redis TTL is the fallback for a lost
                # connection; never hide the original result or exception.
                logger.warning("Chat lease release failed, relying on expiry")
                return False
        deadline, owner = self._mem.get(claim.key, (0, None))
        if owner != claim.lease or deadline <= monotonic():
            return False
        if raw is None:
            del self._mem[claim.key]
        else:
            self._mem[claim.key] = (monotonic() + self._TTL_SECONDS, raw)
        return True


_idempotency_store: Optional[LexiIdempotencyStore] = None


def get_lexi_idempotency_store() -> LexiIdempotencyStore:
    global _idempotency_store
    if _idempotency_store is None:
        _idempotency_store = LexiIdempotencyStore()
    return _idempotency_store
