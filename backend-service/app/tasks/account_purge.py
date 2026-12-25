"""Celery tasks: remove a deleted learner's data from ai-service."""

from __future__ import annotations

import asyncio
import logging

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db
from app.services.ai_data_purge import purge_ai_data, sweep_deleted_accounts

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.tasks.account_purge.purge_deleted_account",
    autoretry_for=(Exception,),
    retry_backoff=30,
    retry_backoff_max=3600,
    max_retries=8,
)
def purge_deleted_account(user_id: str) -> dict[str, int]:
    deleted = asyncio.run(purge_ai_data([user_id]))
    logger.info("AI data purged for deleted account %s: %s", user_id, deleted)
    return deleted


@celery_app.task(name="app.tasks.account_purge.sweep_deleted_accounts")
def sweep_deleted_accounts_task() -> dict[str, int]:
    return asyncio.run(_sweep())


async def _sweep() -> dict[str, int]:
    try:
        async with AsyncSessionLocal() as db:
            result = await sweep_deleted_accounts(db)
        logger.info("Deleted-account sweep result: %s", result)
        return result
    finally:
        await close_db()
