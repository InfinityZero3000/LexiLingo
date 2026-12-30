"""Admin-only API for Notification Campaign Agent jobs."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import _get_user_role_level, require_resource
from app.models.rbac import AuditLog
from app.models.user import User
from app.schemas.notification_campaign import (
    NotificationCampaignJobCreate,
    NotificationCampaignJobResponse,
    ScheduledPushConfig,
)
from app.schemas.response import ApiResponse
from app.services.notification_campaign.delivery import RECIPIENTS_KEPT
from app.services.notification_campaign_jobs import (
    ACTIVE_STATUSES,
    NotificationCampaignJobService,
)
from app.tasks.notification_campaign import deliver_campaign, run_notification_campaign_job

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/notification-campaign", tags=["Notification Campaign"])


def _require_enabled() -> None:
    if not settings.NOTIFICATION_CAMPAIGN_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Notification campaign agent is disabled",
        )


def _job_response(job) -> NotificationCampaignJobResponse:
    return NotificationCampaignJobResponse.model_validate(job)


def _audit(
    db: AsyncSession,
    *,
    admin: User,
    action: str,
    resource_id: uuid.UUID,
    details: dict,
) -> None:
    db.add(
        AuditLog(
            user_id=admin.id,
            action=action,
            resource_type="notification_campaign_job",
            resource_id=str(resource_id),
            details=json.dumps(details, sort_keys=True),
        )
    )


async def _enqueue_committed(db: AsyncSession, job) -> None:
    """Hand a committed job to the worker; one the broker refuses is failed, so it can be retried."""
    try:
        task_id = run_notification_campaign_job.delay(str(job.id)).id
    except Exception:
        logger.exception("Could not enqueue notification-campaign job %s", job.id)
        # Locked and read again: the broker may have taken the message before the call broke.
        job = await NotificationCampaignJobService.get(db, job.id, lock=True)
        if job is not None and job.status == "queued":
            await NotificationCampaignJobService.set_failed(db, job, "Could not enqueue notification-campaign job")
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Notification-campaign worker unavailable"
        )
    job.celery_task_id = task_id
    await db.commit()


def _require_job_owner(job, admin: User) -> None:
    if _get_user_role_level(admin) < 2 and job.requested_by_id != admin.id:
        raise HTTPException(status_code=404, detail="Notification-campaign job not found")


@router.post(
    "/jobs",
    response_model=ApiResponse[NotificationCampaignJobResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_job(
    payload: NotificationCampaignJobCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    _require_enabled()
    active_count = await NotificationCampaignJobService.count_active_by_requester(db, admin.id)
    if active_count >= settings.NOTIFICATION_CAMPAIGN_MAX_ACTIVE_JOBS_PER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"You already have {active_count} active notification-campaign jobs. "
                "Wait for existing jobs to complete before creating more."
            ),
        )

    config = {"job_type": payload.job_type, **payload.config}
    job = await NotificationCampaignJobService.create(
        db,
        requested_by_id=admin.id,
        job_type=payload.job_type,
        config=config,
    )
    _audit(db, admin=admin, action="create_notification_campaign_job", resource_id=job.id, details={"job_type": payload.job_type})
    await db.commit()
    await _enqueue_committed(db, job)
    await db.refresh(job)
    return ApiResponse(data=_job_response(job))


@router.get(
    "/jobs",
    response_model=ApiResponse[list[NotificationCampaignJobResponse]],
)
async def list_jobs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    requester_filter = None if _get_user_role_level(admin) >= 2 else admin.id
    jobs = await NotificationCampaignJobService.list_jobs(
        db, limit=limit, offset=offset, requested_by_id=requester_filter
    )
    return ApiResponse(data=[_job_response(j) for j in jobs])


@router.get(
    "/jobs/{job_id}",
    response_model=ApiResponse[NotificationCampaignJobResponse],
)
async def get_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    job = await NotificationCampaignJobService.get(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Notification-campaign job not found")
    _require_job_owner(job, admin)
    return ApiResponse(data=_job_response(job))


@router.post(
    "/jobs/{job_id}/apply",
    response_model=ApiResponse[NotificationCampaignJobResponse],
)
async def apply_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    _require_enabled()
    job = await NotificationCampaignJobService.get(db, job_id, lock=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Notification-campaign job not found")
    _require_job_owner(job, admin)

    if job.status != "preview_ready":
        raise HTTPException(
            status_code=409,
            detail=f"Job is in status '{job.status}' — can only apply 'preview_ready' jobs.",
        )
    if job.blocking_errors:
        raise HTTPException(
            status_code=422,
            detail="Job has blocking errors and cannot be applied.",
        )
    now = datetime.now(UTC)
    send_at = now
    if job.job_type == "scheduled_push":
        send_at = max(now, ScheduledPushConfig.model_validate(job.config).send_at_utc)

    # The worker sends it, now or at its time; the request only confirms.
    await NotificationCampaignJobService.transition(db, job, "scheduled", percent=0)
    job.scheduled_at = send_at
    _audit(
        db,
        admin=admin,
        action="apply_notification_campaign_job",
        resource_id=job.id,
        details={"job_type": job.job_type, "send_at": send_at.isoformat()},
    )
    await db.commit()
    await db.refresh(job)
    if send_at <= now:
        try:
            deliver_campaign.delay(str(job.id))
        except Exception:
            logger.warning("Broker unavailable; the minute scan will send campaign %s", job.id, exc_info=True)
    return ApiResponse(data=_job_response(job))


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=ApiResponse[NotificationCampaignJobResponse],
)
async def cancel_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    # Reads and cancel work with the feature off: it must not take away the way to stop a campaign.
    job = await NotificationCampaignJobService.get(db, job_id, lock=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Notification-campaign job not found")
    _require_job_owner(job, admin)

    if job.status != "scheduled" and job.status not in ACTIVE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot cancel job in status '{job.status}'.",
        )

    await NotificationCampaignJobService.transition(db, job, "cancelled")
    _audit(db, admin=admin, action="cancel_notification_campaign_job", resource_id=job.id, details={})
    await db.commit()
    await db.refresh(job)
    return ApiResponse(data=_job_response(job))


@router.post(
    "/jobs/{job_id}/retry",
    response_model=ApiResponse[NotificationCampaignJobResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("notifications")),
):
    _require_enabled()
    job = await NotificationCampaignJobService.get(db, job_id, lock=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Notification-campaign job not found")
    _require_job_owner(job, admin)

    if job.status not in ("failed", "cancelled"):
        raise HTTPException(
            status_code=409,
            detail=f"Can only retry 'failed' or 'cancelled' jobs (current: '{job.status}').",
        )

    if job.delivery_stats and job.updated_at < datetime.now(UTC) - RECIPIENTS_KEPT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Too old to retry: who already received it is no longer known. Create a new campaign.",
        )

    await NotificationCampaignJobService.transition(db, job, "queued")
    job.error_message = None
    _audit(db, admin=admin, action="retry_notification_campaign_job", resource_id=job.id, details={})
    await db.commit()
    await _enqueue_committed(db, job)
    await db.refresh(job)
    return ApiResponse(data=_job_response(job))
