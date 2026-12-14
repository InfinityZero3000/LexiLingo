"""Push reminders for the study's Post-test: when it opens (day 7) and before it closes (day 9).

One of each per participant at most: the inbox row's ``dedupe_key`` is the
enrolment id, claimed before sending (nurture_service's claim). The inbox row
is the reminder; a push is sent on top when the learner has a device, and the
row is kept even when the push fails, since retrying hourly would be nagging.
No reminder after day 10 — a late sitting is still accepted, but chasing it
would make "late" mean "nagged twice".
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.user import User
from app.services.learning_eval_campaign import is_real_account
from app.services.learning_eval_study import post_window
from app.services.nurture_service import Recipient, _claim, _tokens
from app.services.push_notification_service import PushNotificationService

logger = logging.getLogger(__name__)

POST_OPEN = "learning_eval_post_open"
POST_LAST_CALL = "learning_eval_post_last"
LAST_CALL_AFTER = timedelta(days=9)
ROUTE = "/learning-eval"

_COPY = {
    POST_OPEN: {
        "en": ("Your final test is ready", "Finish the learning study: 30 questions, about 15 minutes."),
        "vi": ("Bài kiểm tra cuối đã sẵn sàng", "Hoàn thành nghiên cứu học tập: 30 câu, khoảng 15 phút."),
    },
    POST_LAST_CALL: {
        "en": ("Last day for your final test", "Your study results count most if you finish today."),
        "vi": ("Hôm nay là hạn làm bài kiểm tra cuối", "Kết quả nghiên cứu chính xác nhất khi bạn hoàn thành hôm nay."),
    },
}


def reminder_copy(kind: str, lang: str | None) -> tuple[str, str]:
    table = _COPY[kind]
    return table.get((lang or "en").split("-")[0].lower(), table["en"])


def due_kind(pre_submitted_at: datetime, now: datetime) -> str | None:
    opens, closes = post_window(pre_submitted_at)
    if now < opens or now >= closes:
        return None
    return POST_LAST_CALL if now >= pre_submitted_at + LAST_CALL_AFTER else POST_OPEN


async def select_due(db: AsyncSession, now: datetime) -> list[tuple[Recipient, str]]:
    rows = (
        await db.execute(
            select(LearningEvalEnrollment, User, LearningEvalAttempt)
            .join(User, User.id == LearningEvalEnrollment.user_id)
            .join(
                LearningEvalAttempt,
                (LearningEvalAttempt.user_id == LearningEvalEnrollment.user_id)
                & (LearningEvalAttempt.form == "pre"),
            )
            .where(
                LearningEvalEnrollment.withdrawn_at.is_(None),
                LearningEvalEnrollment.status == "pre_done",
                LearningEvalAttempt.status == "submitted",
                LearningEvalAttempt.submitted_at.is_not(None),
            )
        )
    ).all()
    sat_post = set(
        (
            await db.execute(
                select(LearningEvalAttempt.user_id).where(
                    LearningEvalAttempt.form == "post", LearningEvalAttempt.status != "in_progress"
                )
            )
        ).scalars()
    )
    due: list[tuple[Recipient, str]] = []
    for enrollment, user, pre in rows:
        if user.id in sat_post or not is_real_account(user):
            continue
        submitted = pre.submitted_at if pre.submitted_at.tzinfo else pre.submitted_at.replace(tzinfo=UTC)
        kind = due_kind(submitted, now)
        if kind is None:
            continue
        due.append(
            (
                Recipient(
                    user_id=user.id,
                    email=user.email,
                    display_name=user.display_name,
                    period=str(enrollment.id),
                    lang=user.native_language,
                ),
                kind,
            )
        )
    return due


async def run_post_reminders(db: AsyncSession, now: datetime | None = None, push=None) -> dict[str, int]:
    if not settings.LEARNING_EVAL_REMINDERS_ENABLED:
        return {"selected": 0, "inbox": 0, "pushed": 0, "duplicate": 0, "push_failed": 0, "disabled": 1}
    now = now or datetime.now(UTC)
    push = push or PushNotificationService()
    result = {"selected": 0, "inbox": 0, "pushed": 0, "duplicate": 0, "push_failed": 0}
    for recipient, kind in await select_due(db, now):
        result["selected"] += 1
        title, body = reminder_copy(kind, recipient.lang)
        if not await _claim(db, recipient, kind, title, body, ROUTE):
            result["duplicate"] += 1
            continue
        result["inbox"] += 1
        tokens = await _tokens(db, recipient.user_id)
        if not tokens:
            continue
        try:
            pushed = await push.send_nurture(tokens=tokens, kind=kind, title=title, body=body, route=ROUTE)
        except Exception:
            logger.exception("Study reminder %s push failed", kind)
            pushed = False
        result["pushed" if pushed else "push_failed"] += 1
    return result
