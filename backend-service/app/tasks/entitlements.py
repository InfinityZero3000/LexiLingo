"""Celery maintenance task for RevenueCat webhook dedup rows."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db
from app.services.entitlement_service import EntitlementService

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.entitlements.prune_revenuecat_webhook_events")
def prune_revenuecat_webhook_events_task() -> dict:
    return asyncio.run(_prune())


async def _prune() -> dict:
    try:
        async with AsyncSessionLocal() as db:
            deleted = await EntitlementService.prune_webhook_events(db, now=datetime.now(UTC))
        logger.info("RevenueCat webhook event prune: %s deleted", deleted)
        return {"deleted": deleted}
    finally:
        await close_db()
