"""FCM sender for Notification Campaign Agent."""

from __future__ import annotations

import logging

from fastapi.concurrency import run_in_threadpool
from firebase_admin import exceptions, messaging

from app.core.firebase_auth import _init_firebase_app
from app.services.push_devices import forget_tokens, unregistered_tokens

logger = logging.getLogger(__name__)

_FCM_BATCH_SIZE = 500  # FCM multicast supports up to 500 tokens per call
# FCM may have accepted the message before one of these was raised.
_UNCERTAIN = (
    exceptions.DeadlineExceededError,
    exceptions.InternalError,
    exceptions.UnavailableError,
    exceptions.UnknownError,
)


def _outcome(result: object) -> str:
    if getattr(result, "success", False):
        return "sent"
    return "unknown" if isinstance(getattr(result, "exception", None), _UNCERTAIN) else "failed"


async def push_to_tokens(
    tokens: list[str],
    *,
    title: str,
    body: str,
    notification_type: str = "campaign",
    deep_link: str | None = None,
) -> dict[str, str]:
    """token -> sent | failed | unknown | skipped (Firebase is not configured)."""
    if not tokens:
        return {}
    try:
        _init_firebase_app()
    except Exception as exc:
        logger.warning("Firebase not configured; skipping campaign push: %s", exc)
        return dict.fromkeys(tokens, "skipped")

    outcome: dict[str, str] = {}
    for start in range(0, len(tokens), _FCM_BATCH_SIZE):
        chunk = tokens[start : start + _FCM_BATCH_SIZE]
        message = messaging.MulticastMessage(
            notification=messaging.Notification(title=title, body=body),
            data={"type": notification_type, "route": deep_link or "/"},
            tokens=chunk,
        )
        try:
            response = await run_in_threadpool(messaging.send_each_for_multicast, message)
        except Exception:
            logger.exception("FCM batch at %d failed", start)
            outcome.update(dict.fromkeys(chunk, "unknown"))
            continue
        outcome.update({token: _outcome(result) for token, result in zip(chunk, response.responses, strict=True)})
        await forget_tokens(unregistered_tokens(chunk, response))
    return outcome
