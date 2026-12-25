"""Bounds for durations a client reports.

Client time is a diagnostic. Rewards and study totals are measured from server
timestamps (`routes/learning.py` answer gaps, `routes/vocabulary.py` review gaps).
A claim over its bound is clamped rather than refused: an honest learner who left
the app open on one question must not lose the answer to a 422.
"""
from typing import Any

MAX_ANSWER_MS = 600_000  # one question or flashcard: 10 minutes
MAX_ATTEMPT_MS = 7_200_000  # one lesson attempt: 2 hours
MAX_ATTEMPT_SECONDS = MAX_ATTEMPT_MS // 1000


def clamp_duration(value: Any, upper: int) -> Any:
    """Clamp a numeric duration into [0, upper]; anything else is left for pydantic to refuse."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if value != value:  # NaN
        return value
    return int(min(max(value, 0), upper))
