"""The concept a learner is struggling with, read from the learner state."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

STRUGGLING_WINDOW_DAYS = 14


STRUGGLING_CHAT_ERRORS = 2


STRUGGLING_MIN_ATTEMPTS = 3


STRUGGLING_MASTERY_BELOW = 0.4


def _within_window(value: Any, now: datetime) -> bool:
    from api.services.learner_overlay import _as_datetime

    moment = _as_datetime(value)
    if moment is None:
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return timedelta(0) <= now - moment <= timedelta(days=STRUGGLING_WINDOW_DAYS)


def struggling_concept(
    concept_states: Mapping[str, Any],
    chat_errors: Mapping[str, Any],
    root_causes: Sequence[Any],
    now: datetime,
) -> str:
    """The root cause a reply reinforces as a recent weakness, "" if none.

    A: chat diagnosed it in two earlier turns inside 14 days (the current turn is stored after
    the reply, so it is not counted). B: graded practice, 3+ attempts, mastery under 0.4, seen in 14 days.
    Chat never moves mastery, so only B reads a LearnerConceptState.
    """
    for concept_id in root_causes:
        key = str(concept_id)
        chat = chat_errors.get(key)
        if isinstance(chat, dict):
            try:
                count = int(chat.get("count_14d") or 0)
            except (TypeError, ValueError):
                count = 0
            if count >= STRUGGLING_CHAT_ERRORS and _within_window(chat.get("last_error_at"), now):
                return key
        info = concept_states.get(key)
        if not isinstance(info, dict):
            continue
        mastery = info.get("mastery_probability")
        try:
            attempts = int(info.get("attempt_count") or 0)
            low = mastery is not None and float(mastery) < STRUGGLING_MASTERY_BELOW
        except (TypeError, ValueError):
            continue
        if attempts >= STRUGGLING_MIN_ATTEMPTS and low and _within_window(info.get("last_interacted_at"), now):
            return key
    return ""
