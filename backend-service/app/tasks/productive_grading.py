"""Celery tasks for shadow grading: prune raw grades past retention, mail alerts when the grader misbehaves."""

from __future__ import annotations

import asyncio
import logging

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db
from app.core.redis import RedisClient
from app.services import productive_grade_stats

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.productive_grading.prune_productive_grades")
def prune_productive_grades_task() -> dict:
    return asyncio.run(_prune())


@celery_app.task(name="app.tasks.productive_grading.check_productive_grading_health")
def check_productive_grading_health_task() -> dict:
    return asyncio.run(_check())


async def _prune() -> dict:
    try:
        async with AsyncSessionLocal() as db:
            cleared = await productive_grade_stats.prune_raw_grades(db)
        logger.info("Productive grade prune cleared %s rows", cleared)
        return {"cleared": cleared}
    finally:
        await close_db()


async def _check() -> dict:
    if not RedisClient.is_connected():
        await RedisClient.connect()
    try:
        redis = await RedisClient.get_instance()
        if redis is None:
            return {"skipped": "redis unavailable"}
        async with AsyncSessionLocal() as db:
            result = await productive_grade_stats.run_health_check(db, redis)
        logger.info("Productive grading health check: %s", result)
        return result
    finally:
        await RedisClient.close()
        await close_db()
