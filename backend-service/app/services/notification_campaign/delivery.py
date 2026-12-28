"""Send a confirmed campaign: frozen audience, small batches, nobody twice.

`scheduled` -> `sending` freezes the audience into `notification_campaign_recipients`. Each batch
is claimed and committed before anything leaves, so a worker that dies mid-batch leaves claimed
rows whose outcome is unknown. Those are reported as `unknown` and never sent again.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.notification import Notification
from app.models.notification_campaign import NotificationCampaignJob, NotificationCampaignRecipient
from app.models.user import User, UserDevice
from app.services.notification_campaign.segmenter import audience_filters, segment_users
from app.services.notification_campaign.sender import push_to_tokens
from app.services.notification_campaign_jobs import NotificationCampaignJobService
from app.services.push_devices import push_allowed_clause

logger = logging.getLogger(__name__)

BATCH_USERS = 200
# A batch takes seconds; a claim this old belongs to a worker that is gone.
CLAIM_STALE_AFTER = timedelta(minutes=15)
# A job nobody advanced for this long is picked up again by the beat scan.
RESUME_AFTER = timedelta(minutes=5)
CAMPAIGN_GIVE_UP_AFTER = timedelta(hours=24)
# A message written for 20:00 is not sent the next morning: past this it is failed for a person to look at.
START_WITHIN = timedelta(hours=2)
RECIPIENTS_KEPT = timedelta(days=90)

_R = NotificationCampaignRecipient


def _copy(job: NotificationCampaignJob) -> dict[str, str | None]:
    content = job.config.get("content", {})
    ai_copy = (job.artifact or {}).get("ai_copy") or {}
    return {
        "title": ai_copy.get("title", content.get("title", "")),
        "body": ai_copy.get("body", content.get("body", "")),
        "notification_type": content.get("notification_type", "campaign"),
        "deep_link": content.get("deep_link"),
    }


async def due_job_ids(db: AsyncSession, now: datetime) -> list[uuid.UUID]:
    """Confirmed campaigns whose time has come, and sends that stopped half way."""
    if not settings.NOTIFICATION_CAMPAIGN_ENABLED:
        return []
    job = NotificationCampaignJob
    rows = await db.execute(
        select(job.id)
        .where(
            ((job.status == "scheduled") & (job.scheduled_at <= now))
            | ((job.status == "sending") & (job.updated_at < now - RESUME_AFTER))
        )
        .order_by(job.scheduled_at)
    )
    return list(rows.scalars())


async def _start(db: AsyncSession, job: NotificationCampaignJob, now: datetime) -> None:
    """Freeze the audience. A retry keeps the rows it has: only definite failures go out again."""
    audience = job.config.get("audience", {})
    segment = await segment_users(
        db, audience_type=audience.get("type", "all"), filters=audience_filters(job.job_type, audience)
    )
    known = set((await db.execute(select(_R.user_id).where(_R.job_id == job.id))).scalars())
    fresh = [uid for uid in map(uuid.UUID, segment.user_ids) if uid not in known]
    if fresh:
        await db.execute(insert(_R), [{"job_id": job.id, "user_id": uid, "status": "pending"} for uid in fresh])
    await db.execute(
        update(_R).where(_R.job_id == job.id, _R.status == "failed").values(status="pending", claimed_at=None)
    )
    await NotificationCampaignJobService.transition(db, job, "sending", percent=0)
    job.updated_at = now
    await db.commit()


async def _claim(db: AsyncSession, job_id: uuid.UUID, now: datetime) -> list[uuid.UUID]:
    batch = (
        select(_R.user_id)
        .where(_R.job_id == job_id, _R.status == "pending")
        .order_by(_R.user_id)
        .limit(BATCH_USERS)
        .with_for_update(skip_locked=True)
    )
    users = list((await db.execute(batch)).scalars())
    if users:
        await db.execute(
            update(_R)
            .where(_R.job_id == job_id, _R.user_id.in_(users))
            .values(status="claimed", claimed_at=now)
        )
    return users


async def _settle(db: AsyncSession, job_id: uuid.UUID, users: list[uuid.UUID], status: str) -> None:
    if users:
        await db.execute(
            update(_R).where(_R.job_id == job_id, _R.user_id.in_(users)).values(status=status)
        )


async def _push_batch(db: AsyncSession, job: NotificationCampaignJob, users: list[uuid.UUID]) -> None:
    rows = await db.execute(
        select(UserDevice.user_id, UserDevice.fcm_token)
        .join(User, User.id == UserDevice.user_id)
        .where(
            UserDevice.user_id.in_(users),
            UserDevice.fcm_token.is_not(None),
            UserDevice.fcm_token != "",
            User.is_active.is_(True),
            push_allowed_clause(),
        )
    )
    tokens: dict[uuid.UUID, set[str]] = {}
    for user_id, token in rows:
        tokens.setdefault(user_id, set()).add(token)
    # The claim is committed before FCM hears anything: a crash after this never sends twice.
    await db.commit()

    outcome = await push_to_tokens(sorted({t for owned in tokens.values() for t in owned}), **_copy(job))
    by_status: dict[str, list[uuid.UUID]] = {}
    for user_id in users:
        owned = tokens.get(user_id)
        states = {outcome.get(t, "unknown") for t in owned} if owned else {"skipped"}
        # One phone reached is a learner reached; an unknown one must not be retried.
        status = next(s for s in ("sent", "unknown", "failed", "skipped") if s in states)
        by_status.setdefault(status, []).append(user_id)
    for status, group in by_status.items():
        await _settle(db, job.id, group, status)


async def _in_app_batch(
    db: AsyncSession, job: NotificationCampaignJob, users: list[uuid.UUID], now: datetime
) -> None:
    """Inbox rows and their outcome share one transaction, so they cannot disagree."""
    copy = _copy(job)
    alive = set((await db.execute(select(User.id).where(User.id.in_(users), User.is_active.is_(True)))).scalars())
    rows = [
        {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "title": copy["title"],
            "body": copy["body"],
            "type": copy["notification_type"],
            "data": {"route": copy["deep_link"] or "/", "campaign": True},
            "is_read": False,
            "created_at": now,
        }
        for user_id in users
        if user_id in alive
    ]
    if rows:
        await db.execute(insert(Notification), rows)
    await _settle(db, job.id, [r["user_id"] for r in rows], "sent")
    await _settle(db, job.id, [uid for uid in users if uid not in alive], "skipped")


async def _counts(db: AsyncSession, job_id: uuid.UUID) -> dict[str, int]:
    rows = await db.execute(select(_R.status, func.count()).where(_R.job_id == job_id).group_by(_R.status))
    return {status: count for status, count in rows}


async def _report(db: AsyncSession, job: NotificationCampaignJob, now: datetime) -> bool:
    """Store progress; True when every recipient has an outcome."""
    await db.execute(
        update(_R)
        .where(_R.job_id == job.id, _R.status == "claimed", _R.claimed_at < now - CLAIM_STALE_AFTER)
        .values(status="unknown")
    )
    counts = await _counts(db, job.id)
    total = sum(counts.values())
    open_rows = counts.get("pending", 0) + counts.get("claimed", 0)
    job.delivery_stats = {
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "skipped": counts.get("skipped", 0),
        "unknown": counts.get("unknown", 0),
        "total": total,
    }
    job.progress = {
        **(job.progress or {}),
        "percent": round(100 * (total - open_rows) / total) if total else 100,
    }
    job.updated_at = now
    return open_rows == 0


async def deliver(db: AsyncSession, job_id: uuid.UUID, now: datetime | None = None) -> dict:
    """Advance one campaign until it is finished. Safe to run twice at once."""
    clock = (lambda: now) if now else (lambda: datetime.now(UTC))
    job = await NotificationCampaignJobService.get(db, job_id, lock=True)
    if job is None or job.status not in ("scheduled", "sending") or not settings.NOTIFICATION_CAMPAIGN_ENABLED:
        status = job.status if job else None  # a rollback expires the row
        await db.rollback()
        return {"job_id": str(job_id), "status": status}
    if job.status == "scheduled":
        if job.scheduled_at and job.scheduled_at > clock():
            await db.rollback()
            return {"job_id": str(job_id), "status": "scheduled"}
        # Before the audience is read, so a start that keeps failing ends here too.
        if job.scheduled_at and job.scheduled_at < clock() - START_WITHIN:
            await NotificationCampaignJobService.set_failed(
                db, job, "The campaign could not start within 2 hours of its time, so it was not sent."
            )
            await db.commit()
            return {"job_id": str(job_id), "status": "failed"}
        await _start(db, job, clock())
    elif not await _counts(db, job_id):
        # Started by a release that sent inside the request and kept no list of who was reached.
        await NotificationCampaignJobService.set_failed(
            db, job, "Interrupted while sending: who received it is not known. Create a new campaign to resend."
        )
        await db.commit()
        return {"job_id": str(job_id), "status": "failed"}
    elif job.scheduled_at and job.scheduled_at < clock() - CAMPAIGN_GIVE_UP_AFTER:
        await _report(db, job, clock())
        await NotificationCampaignJobService.set_failed(
            db, job, "The campaign could not be finished within 24 hours. A retry skips everyone already reached."
        )
        await db.commit()
        return {"job_id": str(job_id), "status": "failed"}
    else:
        await db.commit()

    while True:
        # Read again before every batch: a cancel or the off switch stops the rest.
        job = await NotificationCampaignJobService.get(db, job_id, lock=True)
        if job is None or job.status != "sending" or not settings.NOTIFICATION_CAMPAIGN_ENABLED:
            await db.commit()
            return {"job_id": str(job_id), "status": job.status if job else None}
        users = await _claim(db, job_id, clock())
        if not users:
            break
        if job.job_type == "in_app_broadcast":
            await _in_app_batch(db, job, users, clock())
        else:
            await _push_batch(db, job, users)
        job = await NotificationCampaignJobService.get(db, job_id, lock=True)
        if job is not None:
            await _report(db, job, clock())
        await db.commit()

    if await _report(db, job, clock()):
        await NotificationCampaignJobService.transition(db, job, "completed", percent=100)
    await db.commit()
    return {"job_id": str(job_id), "status": job.status, **job.delivery_stats}


async def prune_recipients(db: AsyncSession, now: datetime) -> int:
    """Totals stay on the job; who got a campaign months ago is not needed."""
    job = NotificationCampaignJob
    old = select(job.id).where(
        job.status.in_(("completed", "failed", "cancelled")), job.updated_at < now - RECIPIENTS_KEPT
    )
    result = await db.execute(_R.__table__.delete().where(_R.job_id.in_(old)))
    await db.commit()
    return result.rowcount or 0
