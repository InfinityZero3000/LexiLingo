"""Fixed recruitment windows and real-account eligibility for production studies."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.config import settings


def is_real_account(user: Any) -> bool:
    email = (user.email or "").lower()
    return bool(
        user.is_active
        and user.role_slug == "user"
        and not email.endswith((".invalid", "@loadtest.local"))
        and not email.startswith(("perf-load-", "loadtest-", "perf-test-"))
    )


def enrollment_open(now: datetime) -> bool:
    start, end = settings.LEARNING_EVAL_ENROLLMENT_OPENS_AT, settings.LEARNING_EVAL_ENROLLMENT_CLOSES_AT
    if start is None or end is None:
        return not settings.is_production
    return start <= now < end


def campaign_payload(now: datetime) -> dict[str, Any]:
    start, end = settings.LEARNING_EVAL_ENROLLMENT_OPENS_AT, settings.LEARNING_EVAL_ENROLLMENT_CLOSES_AT
    return {
        "id": settings.LEARNING_EVAL_CAMPAIGN_ID or None,
        "enrollment_opens_at": start.isoformat() if start else None,
        "enrollment_closes_at": end.isoformat() if end else None,
        "enrollment_open": enrollment_open(now),
    }
