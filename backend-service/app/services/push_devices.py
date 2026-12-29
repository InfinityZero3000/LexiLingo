"""Who may be pushed to, and which device tokens are still alive."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from firebase_admin import messaging
from sqlalchemy import ColumnElement, exists, update
from sqlalchemy.orm import aliased

from app.core.database import AsyncSessionLocal
from app.models.reminder import UserReminderPreference
from app.models.user import User, UserDevice

logger = logging.getLogger(__name__)


def push_allowed_clause() -> ColumnElement[bool]:
    """The learner did not turn push off. No preference row means the default, on."""
    preference = aliased(UserReminderPreference)
    return ~exists().where(preference.user_id == User.id, preference.push_enabled.is_(False))


def unregistered_tokens(tokens: Sequence[str], response: Any) -> list[str]:
    """Tokens FCM says no longer exist (app removed, or the token was replaced)."""
    return [
        token
        for token, result in zip(tokens, getattr(response, "responses", None) or [])
        if isinstance(getattr(result, "exception", None), messaging.UnregisteredError)
    ]


async def forget_tokens(tokens: Sequence[str]) -> None:
    """Best effort and in its own transaction: a push already sent must not fail here."""
    if not tokens:
        return
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(
                update(UserDevice).where(UserDevice.fcm_token.in_(tokens)).values(fcm_token=None)
            )
            await db.commit()
        logger.info("Forgot %d dead FCM token(s)", len(tokens))
    except Exception:
        logger.warning("Could not forget dead FCM tokens", exc_info=True)
