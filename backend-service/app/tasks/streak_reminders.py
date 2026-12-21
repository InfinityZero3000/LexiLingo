"""Celery task: hourly streak-at-risk pushes, each in the learner's own evening."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.core.celery_app import celery_app
from app.core.database import AsyncSessionLocal, close_db
from app.services.nurture_service import (
    STREAK_RISK_PUSH,
    _claim,
    _release,
    _tokens,
    select_streak_risk,
)
from app.services.push_copy import nudge_copy
from app.services.push_notification_service import PushNotificationService

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.streak_reminders.send_streak_alerts")
def send_streak_alerts() -> dict:
    return asyncio.run(_with_db_cleanup(_send_streak_alerts()))


async def _with_db_cleanup(coro):
    try:
        return await coro
    finally:
        await close_db()


async def _send_streak_alerts(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    result = {"sent": 0, "skipped": 0, "total": 0, "ts": now.isoformat()}

    async with AsyncSessionLocal() as db:
        recipients = await select_streak_risk(db, now, push=True)
        push = PushNotificationService()
        for recipient in recipients:
            title, body = nudge_copy("streak_at_risk", recipient.lang, days=recipient.streak_days)
            # The claim is the inbox row, so a redelivered task cannot push twice.
            if not await _claim(db, recipient, STREAK_RISK_PUSH, title, body, "/"):
                continue
            try:
                ok = await push.send_streak_at_risk(
                    tokens=await _tokens(db, recipient.user_id),
                    current_streak=recipient.streak_days,
                    title=title,
                    body=body,
                )
            except Exception:
                logger.exception("Streak push failed for user %s", recipient.user_id)
                ok = False
            if ok:
                result["sent"] += 1
            else:
                result["skipped"] += 1
                await _release(db, recipient, STREAK_RISK_PUSH)

    result["total"] = result["sent"] + result["skipped"]
    logger.info("Streak alert scan: %s", result)
    return result
