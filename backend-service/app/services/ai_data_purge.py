"""Deleting an account also deletes what ai-service keeps about the learner (chat, Lexi's memory)."""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.user import User

logger = logging.getLogger(__name__)

_BATCH = 500


async def _call(method: str, path: str, json: dict | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
        response = await client.request(
            method,
            f"{settings.AI_SERVICE_URL.rstrip('/')}/internal/learner-data/{path}",
            headers={"X-Admin-Api-Key": os.getenv("AI_ADMIN_API_KEY", "").strip()},
            json=json,
        )
    response.raise_for_status()
    return response.json()


async def purge_ai_data(user_ids: Sequence[UUID | str]) -> dict[str, int]:
    """Raises when ai-service cannot confirm, so the caller retries."""
    return (await _call("POST", "purge", {"user_ids": [str(u) for u in user_ids]}))["deleted"]


def queue_ai_data_purge(user_id: UUID) -> None:
    """Call after the commit. A purge that cannot be queued is caught by the daily sweep."""
    try:
        from app.tasks.account_purge import purge_deleted_account

        purge_deleted_account.apply_async(args=[str(user_id)], retry=False)
    except Exception as exc:  # noqa: BLE001 - the account is already gone; the response must say so
        logger.warning("Could not queue the AI data purge for %s: %s", user_id, type(exc).__name__)


async def sweep_deleted_accounts(db: AsyncSession) -> dict[str, int]:
    """Purge data whose account no longer exists: lost jobs, and chat turns that finished after the delete."""
    # Owners first: an account created in between is then in `users` by the time it is looked up.
    owners = [UUID(u) for u in (await _call("GET", "owners"))["user_ids"]]
    if not owners:
        return {"owners": 0, "purged": 0}
    alive = set((await db.scalars(select(User.id).where(User.id.in_(owners)))).all())
    await db.rollback()
    if not alive:
        # Every owner missing means the wrong database (a restore, a staging copy), not mass deletion.
        logger.error("AI data sweep refused: none of %d owners exists in users", len(owners))
        return {"owners": len(owners), "purged": 0}
    gone = [u for u in owners if u not in alive]
    for start in range(0, len(gone), _BATCH):
        await purge_ai_data(gone[start : start + _BATCH])
    return {"owners": len(owners), "purged": len(gone)}
