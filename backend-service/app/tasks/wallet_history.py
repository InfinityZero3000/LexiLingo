"""Celery maintenance task for the gem ledger."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from datetime import UTC, datetime

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db
from app.services.wallet_retention_service import prune_wallet_transactions

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.wallet_history.prune_wallet_transactions")
def prune_wallet_transactions_task() -> dict:
    return asyncio.run(_prune_wallet_transactions())


async def _prune_wallet_transactions() -> dict:
    try:
        async with AsyncSessionLocal() as db:
            result = await prune_wallet_transactions(db, now=datetime.now(UTC))
        payload = asdict(result) | {"cutoff": result.cutoff.isoformat()}
        logger.info("Wallet history prune result: %s", payload)
        return payload
    finally:
        # Celery creates a fresh event loop for each asyncio.run() invocation.
        await close_db()
