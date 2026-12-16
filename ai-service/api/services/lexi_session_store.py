"""Redis-backed Lexi session + message store with in-memory fallback."""

import json
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import timedelta
from time import monotonic
from typing import Any, Dict, List, Optional

# Lexi history retention in Mongo. TTL only fires on BSON Dates and every Lexi
# timestamp is an ISO string, so the TTL indexes read two Date fields instead:
# `last_activity_at` on lexi_sessions, `stored_at` on lexi_messages.
LEXI_RETENTION_SECONDS = 90 * 24 * 60 * 60
# Redis keeps only the newest messages per session; the prompt uses 12 and the
# history endpoints fall back to Mongo when the cache is shorter than message_count.
LEXI_MESSAGE_CACHE_LIMIT = 50


@dataclass
class _CachedSession:
    deadline: float
    metadata: Optional[Dict[str, Any]] = None
    messages: List[Dict[str, Any]] = field(default_factory=list)


class LexiSessionStore:
    """
    Persists Lexi sessions & messages in Redis.
    Falls back to in-memory dicts when Redis is unavailable so the
    chat endpoint still works during local dev without Redis.
    """

    _SESSION_PREFIX = "lexi:session:"
    _MSG_PREFIX = "lexi:msgs:"
    _TTL = timedelta(hours=24)

    _MEMORY_LIMIT = 512

    def __init__(self):
        self._memory: OrderedDict[str, _CachedSession] = OrderedDict()

    def _local(self, sid: str, *, create: bool = False) -> Optional[_CachedSession]:
        """Idle TTL and LRU use the same ordering. Evict history with its owner."""
        now = monotonic()
        while self._memory and next(iter(self._memory.values())).deadline <= now:
            self._memory.popitem(last=False)
        entry = self._memory.pop(sid, None)
        if entry is None:
            if not create:
                return None
            if len(self._memory) >= self._MEMORY_LIMIT:
                self._memory.popitem(last=False)
            entry = _CachedSession(deadline=0)
        entry.deadline = now + self._TTL.total_seconds()
        self._memory[sid] = entry
        return entry

    async def _redis(self):
        try:
            from api.core.redis_client import get_redis
            return await get_redis()
        except Exception:
            return None

    async def get_session(self, sid: str) -> Optional[Dict[str, Any]]:
        r = await self._redis()
        if r:
            raw = await r.get(f"{self._SESSION_PREFIX}{sid}")
            if raw:
                return json.loads(raw)
            return None
        entry = self._local(sid)
        return entry.metadata if entry else None

    async def set_session(self, sid: str, data: Dict[str, Any]):
        r = await self._redis()
        if r:
            await r.set(
                f"{self._SESSION_PREFIX}{sid}",
                json.dumps(data),
                ex=self._TTL,
            )
        else:
            self._local(sid, create=True).metadata = data

    async def has_session(self, sid: str) -> bool:
        return (await self.get_session(sid)) is not None

    async def get_messages(self, sid: str) -> List[Dict[str, Any]]:
        r = await self._redis()
        if r:
            raw_list = await r.lrange(f"{self._MSG_PREFIX}{sid}", 0, -1)
            return [json.loads(m) for m in raw_list] if raw_list else []
        entry = self._local(sid)
        return entry.messages if entry else []

    async def get_session_with_messages(
        self,
        sid: str,
    ) -> tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
        r = await self._redis()
        if r:
            pipe = r.pipeline(transaction=False)
            pipe.get(f"{self._SESSION_PREFIX}{sid}")
            pipe.lrange(f"{self._MSG_PREFIX}{sid}", 0, -1)
            raw_session, raw_messages = await pipe.execute()
            session = json.loads(raw_session) if raw_session else None
            messages = [json.loads(m) for m in raw_messages] if raw_messages else []
            return session, messages

        entry = self._local(sid)
        return (entry.metadata, entry.messages) if entry else (None, [])

    async def append_message(self, sid: str, msg: Dict[str, Any]):
        await self.append_messages(sid, [msg])

    async def append_messages(self, sid: str, messages: List[Dict[str, Any]]):
        messages = list(messages)
        if not messages:
            return

        r = await self._redis()
        if r:
            key = f"{self._MSG_PREFIX}{sid}"
            pipe = r.pipeline(transaction=False)
            pipe.rpush(key, *[json.dumps(msg) for msg in messages])
            pipe.ltrim(key, -LEXI_MESSAGE_CACHE_LIMIT, -1)
            pipe.expire(key, self._TTL)
            await pipe.execute()
        else:
            bucket = self._local(sid, create=True).messages
            bucket.extend(messages)
            del bucket[:-LEXI_MESSAGE_CACHE_LIMIT]

    async def init_messages(self, sid: str):
        """Ensure the message list exists (no-op for Redis, inits list for mem)."""
        if await self._redis() is None:
            self._local(sid, create=True)

    async def delete_session(self, sid: str):
        r = await self._redis()
        if r:
            await r.delete(f"{self._SESSION_PREFIX}{sid}")
        self._memory.pop(sid, None)

    async def delete_messages(self, sid: str):
        r = await self._redis()
        if r:
            await r.delete(f"{self._MSG_PREFIX}{sid}")
        entry = self._local(sid)
        if entry:
            entry.messages.clear()


_store: Optional[LexiSessionStore] = None


def get_lexi_store() -> LexiSessionStore:
    global _store
    if _store is None:
        _store = LexiSessionStore()
    return _store
