"""Redis integration contract shared by chat and streaming workers."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from redis.asyncio import Redis

from api.services.lexi_idempotency_store import IdempotencyClaim, LexiIdempotencyStore


@pytest.mark.asyncio
async def test_redis_claim_excludes_other_workers_and_fences_expired_owner(monkeypatch):
    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL to an isolated Redis instance")
    async with Redis.from_url(url) as redis:
        async def client(self):
            return redis

        monkeypatch.setattr(LexiIdempotencyStore, "_redis", client)
        args = dict(user_id="test", session_id=uuid4().hex, idempotency_key="key", request_hash="h")
        workers = [LexiIdempotencyStore() for _ in range(16)]
        replies = await asyncio.gather(
            *(worker.replay_or_claim(**args) for worker in workers), return_exceptions=True
        )
        [owner] = [reply for reply in replies if isinstance(reply, IdempotencyClaim)]
        try:
            assert sum(isinstance(r, HTTPException) and r.status_code == 409 for r in replies) == 15
            await redis.pexpire(owner.key, 0)
            worker = workers[0]
            successor = await worker.replay_or_claim(**args)
            assert not await worker.renew(owner)
            assert not await worker.finish(owner)
            assert not await worker.finish(owner, {"answer": "expired"})
            assert await worker.renew(successor)
            assert await worker.finish(successor, {"answer": "ok"})
            assert not await worker.finish(successor)
            assert await workers[-1].replay_or_claim(**args) == {"answer": "ok"}
            with pytest.raises(HTTPException) as conflict:
                await worker.replay_or_claim(**{**args, "request_hash": "different"})
            assert conflict.value.status_code == 409
        finally:
            await redis.delete(owner.key)
