"""Celery orchestration for Notification Campaign Agent jobs."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime

import httpx

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_db

logger = logging.getLogger(__name__)


class JobCancelled(Exception):
    pass


@celery_app.task(name="app.tasks.notification_campaign.run_notification_campaign_job")
def run_notification_campaign_job(job_id: str) -> dict:
    return asyncio.run(_with_db_cleanup(_run_notification_campaign_job(uuid.UUID(job_id))))


@celery_app.task(name="app.tasks.notification_campaign.deliver_campaign")
def deliver_campaign(job_id: str) -> dict:
    return asyncio.run(_with_db_cleanup(_deliver_campaign(uuid.UUID(job_id))))


@celery_app.task(name="app.tasks.notification_campaign.dispatch_due_campaigns")
def dispatch_due_campaigns() -> dict:
    """Beat, every minute: confirmed campaigns that are due, and sends that stopped half way."""
    due = asyncio.run(_with_db_cleanup(_due_campaigns()))
    for job_id in due:
        # The next scan asks again, so a busy worker must not find a pile of these.
        deliver_campaign.apply_async(args=[job_id], expires=55)
    return {"dispatched": len(due)}


@celery_app.task(name="app.tasks.notification_campaign.prune_campaign_recipients")
def prune_campaign_recipients() -> dict:
    return asyncio.run(_with_db_cleanup(_prune_campaign_recipients()))


async def _deliver_campaign(job_id: uuid.UUID) -> dict:
    from app.services.notification_campaign.delivery import deliver

    async with AsyncSessionLocal() as db:
        result = await deliver(db, job_id)
    logger.info("Campaign delivery: %s", result)
    return result


async def _due_campaigns() -> list[str]:
    from app.services.notification_campaign.delivery import due_job_ids

    async with AsyncSessionLocal() as db:
        return [str(job_id) for job_id in await due_job_ids(db, datetime.now(UTC))]


async def _prune_campaign_recipients() -> dict:
    from app.services.notification_campaign.delivery import prune_recipients

    async with AsyncSessionLocal() as db:
        return {"deleted": await prune_recipients(db, datetime.now(UTC))}


async def _with_db_cleanup(coro):
    try:
        return await coro
    finally:
        await close_db()


async def _run_notification_campaign_job(job_id: uuid.UUID) -> dict:
    from app.services.notification_campaign.segmenter import audience_filters, segment_users
    from app.services.notification_campaign_jobs import NotificationCampaignJobService

    async with AsyncSessionLocal() as db:
        job = await NotificationCampaignJobService.get(db, job_id, lock=True)
        if job is None:
            raise LookupError(f"Notification-campaign job {job_id} does not exist")
        if job.status == "cancelled":
            return {"job_id": str(job_id), "status": "cancelled"}
        if job.status != "queued":
            return {"job_id": str(job_id), "status": job.status}

        cfg = job.config
        use_ai_copy: bool = bool(cfg.get("content", {}).get("use_ai_copy", False))

        try:
            # Stage 1: segmenting
            await NotificationCampaignJobService.transition(
                db, job, "segmenting", percent=20, stage="segmenting"
            )
            await db.commit()

            audience_cfg = cfg.get("audience", {})
            segment = await segment_users(
                db,
                audience_type=audience_cfg.get("type", "all"),
                filters=audience_filters(job.job_type, audience_cfg),
            )

            # Stage 2: generating (AI copy or passthrough)
            job = await NotificationCampaignJobService.get(db, job_id, lock=True)
            if job is None or job.status == "cancelled":
                raise JobCancelled

            await NotificationCampaignJobService.transition(
                db, job, "generating", percent=50, stage="generating"
            )
            await db.commit()

            ai_copy = await _fetch_ai_copy(cfg, segment) if use_ai_copy else None

            # Stage 3: validating
            job = await NotificationCampaignJobService.get(db, job_id, lock=True)
            if job is None or job.status == "cancelled":
                raise JobCancelled

            await NotificationCampaignJobService.transition(
                db, job, "validating", percent=80, stage="validating"
            )
            await db.commit()

            warnings: list[str] = []
            if use_ai_copy and ai_copy is None:
                warnings.append("AI copy could not be generated; the preview uses your original text.")
            blocking_errors: list[str] = []

            if segment.audience_size == 0:
                blocking_errors.append(
                    "No users match the selected audience filters. "
                    "Adjust the segment criteria before applying."
                )

            content_cfg = cfg.get("content", {})
            fcm_eligible = len(segment.fcm_token_map)

            if job.job_type in ("targeted_push", "scheduled_push") and fcm_eligible == 0:
                blocking_errors.append(
                    "No users in the segment have FCM tokens registered. "
                    "Use 'In-App Broadcast' instead, or wait for users to register devices."
                )

            artifact = {
                "audience_size": segment.audience_size,
                "fcm_eligible": fcm_eligible,
                "sample_users": segment.sample_users,
                "filter_summary": segment.filter_summary,
                "content_preview": {
                    "title": content_cfg.get("title", ""),
                    "body": content_cfg.get("body", ""),
                },
            }

            if ai_copy:
                artifact["ai_copy"] = ai_copy
                artifact["content_preview"] = {
                    "title": ai_copy.get("title", content_cfg.get("title", "")),
                    "body": ai_copy.get("body", content_cfg.get("body", "")),
                }

            if job.job_type == "scheduled_push":
                send_at = cfg.get("send_at")
                if send_at:
                    artifact["scheduled_for"] = send_at

            job = await NotificationCampaignJobService.get(db, job_id, lock=True)
            if job is None or job.status == "cancelled":
                raise JobCancelled

            await NotificationCampaignJobService.set_preview(
                db,
                job,
                artifact=artifact,
                warnings=warnings,
                blocking_errors=blocking_errors,
            )
            await db.commit()

            logger.info("Notification-campaign job %s reached preview_ready", job_id)
            return {"job_id": str(job_id), "status": "preview_ready"}

        except JobCancelled:
            await db.rollback()
            logger.info("Notification-campaign job %s was cancelled", job_id)
            # Safety guard: ensure `cancelled` is persisted even if the cancel route
            # committed between two of our commits (leaving an intermediate status).
            async with AsyncSessionLocal() as cancel_db:
                cancel_job = await NotificationCampaignJobService.get(cancel_db, job_id, lock=True)
                if cancel_job and cancel_job.status not in ("cancelled", "completed", "failed"):
                    cancel_job.status = "cancelled"
                    cancel_job.updated_at = datetime.now(UTC)
                    await cancel_db.commit()
            return {"job_id": str(job_id), "status": "cancelled"}
        except Exception as exc:
            await db.rollback()
            logger.exception("Notification-campaign job %s failed: %s", job_id, exc)
            async with AsyncSessionLocal() as err_db:
                err_job = await NotificationCampaignJobService.get(err_db, job_id, lock=True)
                if err_job:
                    await NotificationCampaignJobService.set_failed(err_db, err_job, str(exc))
                    await err_db.commit()
            return {"job_id": str(job_id), "status": "failed", "error": str(exc)}


def _generate_content_url() -> str:
    """AI_SERVICE_URL carries the API prefix; this route lives at the service root."""
    root = settings.AI_SERVICE_URL.rstrip("/").removesuffix("/api/v1")
    return f"{root}/api/notification-agent/generate-content"


async def _fetch_ai_copy(cfg: dict, segment) -> dict | None:
    """Ask ai-service for notification copy; None when it produced nothing new."""
    timeout = settings.NOTIFICATION_CAMPAIGN_AI_TIMEOUT_SECONDS
    ai_admin_key = os.getenv("AI_ADMIN_API_KEY", "").strip()

    content = cfg.get("content", {})
    audience = cfg.get("audience", {})

    payload = {
        "title": content.get("title", ""),
        "body": content.get("body", ""),
        "notification_type": content.get("notification_type", "campaign"),
        "audience_profile": {
            "size": segment.audience_size,
            "cefr_levels": audience.get("filters", {}).get("cefr_levels"),
            "leagues": audience.get("filters", {}).get("leagues"),
            "inactive_days": audience.get("filters", {}).get("inactive_days"),
        },
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                _generate_content_url(),
                headers={"X-Admin-Api-Key": ai_admin_key},
                json=payload,
            )
            if resp.status_code != 200:
                logger.warning("AI copy generation refused: HTTP %s", resp.status_code)
                return None
            data = resp.json()
            return None if data.get("generation_skipped") else data.get("best_variant")
    except Exception as exc:
        logger.warning("AI copy generation failed (skipping): %s", exc)
    return None
