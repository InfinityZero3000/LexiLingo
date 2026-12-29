"""Celery task: nightly row retention (services/retention_service.py)."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_db
from app.services.retention_service import run_retention

logger = logging.getLogger(__name__)


class RetentionIncomplete(RuntimeError):
    pass


@celery_app.task(name="app.tasks.retention.prune_old_rows")
def prune_old_rows() -> dict:
    return asyncio.run(_prune_old_rows())


async def _prune_old_rows() -> dict:
    apply = settings.RETENTION_DELETE_ENABLED
    try:
        async with AsyncSessionLocal() as db:
            report = await run_retention(db, datetime.now(UTC), apply=apply)
        logger.info("Retention %s: %s", "removed" if apply else "would remove", report.rows)
        if report.failed or report.refused:
            # Raised last, so the other rules ran; a failed task reaches Ops Center and the error mail.
            raise RetentionIncomplete(f"failed: {report.failed}; too many rows, not touched: {report.refused}")
        return {"applied": apply, "rows": report.rows}
    finally:
        await close_db()
