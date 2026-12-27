"""Celery task: finish or fail work that a restart left half done."""

from __future__ import annotations

import asyncio

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db


@celery_app.task(name="app.tasks.recovery.recover_interrupted_work")
def recover_interrupted_work() -> dict:
    return asyncio.run(_recover())


async def _recover() -> dict:
    from app.services.ielts_grading_service import sweep_stuck_attempts
    from app.services.stale_agent_jobs import fail_stale_jobs

    try:
        async with AsyncSessionLocal() as db:
            failed_jobs = await fail_stale_jobs(db)
        async with AsyncSessionLocal() as db:
            graded = await sweep_stuck_attempts(db)
        return {"failed_jobs": failed_jobs, "ielts_attempts": graded}
    finally:
        await close_db()
