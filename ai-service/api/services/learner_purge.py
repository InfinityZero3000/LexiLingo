"""Everything ai-service keeps about a learner, for when their account is deleted.

MongoDB holds chat history and what the learner told Lexi about themselves; backend-service owns the
account and has no access to it, so it asks for the data to go.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from uuid import UUID

from motor.motor_asyncio import AsyncIOMotorDatabase

from api.core.redis_client import RedisClient
from api.services import learner_card, lexi_memory

logger = logging.getLogger(__name__)

# Every collection with a `user_id`; tests/test_learner_purge.py fails when a new one is missing here.
USER_COLLECTIONS = (
    lexi_memory.COLLECTION,
    "lexi_messages",
    "lexi_sessions",
    "chat_messages",
    "chat_sessions",
    "learner_observation_spool",
    "ai_interactions",
)


def _is_account_id(value: object) -> bool:
    try:
        UUID(str(value))
        return True
    except ValueError:
        return False


async def owners(db: AsyncIOMotorDatabase) -> list[str]:
    """Account ids that still have data here. Demo and anonymous ids are not accounts."""
    found: set[str] = set()
    for name in USER_COLLECTIONS:
        found.update(str(v) for v in await db[name].distinct("user_id") if _is_account_id(v))
    return sorted(found)


async def purge(db: AsyncIOMotorDatabase, user_ids: Sequence[str]) -> dict[str, int]:
    """Delete these learners' data; returns how many documents went, per collection. Safe to repeat."""
    ids = list(user_ids)
    # Older chat_messages carry only the session, so its owner is looked up before the sessions go.
    sessions = await db["chat_sessions"].distinct("session_id", {"user_id": {"$in": ids}})
    deleted = {
        "chat_messages": (await db["chat_messages"].delete_many({"session_id": {"$in": sessions}})).deleted_count,
        "ai_interactions": (
            await db["ai_interactions"].delete_many({"observation_reconcile.observations.user_id": {"$in": ids}})
        ).deleted_count,
    }
    for name in USER_COLLECTIONS:
        result = await db[name].delete_many({"user_id": {"$in": ids}})
        deleted[name] = deleted.get(name, 0) + result.deleted_count
    await _drop_cached(ids)
    return deleted


async def _drop_cached(user_ids: Sequence[str]) -> None:
    """Redis copies all expire within days, so a failure here must not fail the purge."""
    keys = [f"learner:{u}:{part}" for u in user_ids for part in ("level", "errors", "sessions")]
    try:
        redis = await RedisClient.get_instance()
        await redis.delete(*keys)
        for user_id in user_ids:
            await learner_card.invalidate(user_id)
    except Exception as exc:
        logger.warning("Cached learner data not dropped (it expires on its own): %s", exc)
