"""Fail admin agent jobs whose worker died, so they can be retried."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_agent import ContentAgentJob
from app.models.notification_campaign import NotificationCampaignJob
from app.models.ranking_agent import RankingAgentJob

logger = logging.getLogger(__name__)

# Every stage touches `updated_at`, and none runs this long without doing so.
JOB_STALE_AFTER = timedelta(hours=1)
# These wait for an admin or for the queue, not for a worker that may have died.
_WAITING = ("queued", "preview_ready", "completed", "failed", "cancelled")

INTERRUPTED = "The worker restarted while this job was running. Retry to run it again."
INTERRUPTED_SENDING = (
    "Interrupted while sending: some learners may already have received this. "
    "Retrying sends it to everyone in the audience again."
)


async def fail_stale_jobs(db: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    failed = 0
    for model in (ContentAgentJob, NotificationCampaignJob, RankingAgentJob):
        jobs = (
            await db.execute(
                select(model)
                .where(model.status.notin_(_WAITING), model.updated_at < now - JOB_STALE_AFTER)
                .with_for_update(skip_locked=True)
            )
        ).scalars().all()
        for job in jobs:
            logger.warning("%s %s was stuck in %s", model.__name__, job.id, job.status)
            job.error_message = INTERRUPTED_SENDING if job.status == "sending" else INTERRUPTED
            job.status = "failed"
            job.progress = {**(job.progress or {}), "stage": "failed"}
            job.updated_at = now
            failed += 1
    await db.commit()
    return failed
