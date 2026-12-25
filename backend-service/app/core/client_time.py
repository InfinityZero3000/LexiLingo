"""Bounds for durations a client reports, and the server-side measures that replace them.

Client time is a diagnostic. Rewards and study totals are measured from server
timestamps (lesson answer gaps, review gaps). A claim over its bound is clamped
rather than refused: an honest learner who left the app open on one question
must not lose the answer to a 422.
"""
import math
from datetime import datetime, timezone
from typing import Any

MAX_ANSWER_MS = 600_000  # one question or flashcard: 10 minutes
MAX_ATTEMPT_MS = 7_200_000  # one lesson attempt: 2 hours
MAX_ATTEMPT_SECONDS = MAX_ATTEMPT_MS // 1000
MAX_RESUMABLE_SECONDS = 7 * 24 * 3600  # an IELTS attempt resumed across days; keeps int32 columns safe

FAST_ANSWER_CLAIM_MS = 10_000
FAST_ANSWER_SERVER_MS = 30_000


def clamp_duration(value: Any, upper: int) -> Any:
    """Clamp a numeric duration (number or numeric string) into [0, upper], rounding fractions.

    Anything that is not a finite number is returned unchanged for pydantic to refuse.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return value
    elif isinstance(value, (int, float)):
        number = value
    else:
        return value
    if not math.isfinite(number):
        return value
    return int(round(min(max(number, 0), upper)))


def aware_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def elapsed_ms(since: datetime | None, now: datetime, upper: int) -> int:
    """Server time from ``since`` to ``now`` in [0, upper]; 0 when there is no start."""
    if since is None:
        return 0
    gap = int((aware_utc(now) - aware_utc(since)).total_seconds() * 1000)
    return min(max(gap, 0), upper)


def server_attempt_ms(answer_gaps_ms: int | None, started_at: datetime | None, finished_at: datetime) -> int:
    """Lesson attempt time for rewards: summed answer gaps, never above wall clock or MAX_ATTEMPT_MS."""
    wall = elapsed_ms(started_at, finished_at, MAX_ATTEMPT_MS)
    return min(max(answer_gaps_ms or 0, 0), wall)


def is_fast_answer(claimed_ms: int, server_gap_ms: int) -> bool:
    """The client says under 10 s and the server saw under 30 s (feedback reading and latency included)."""
    return claimed_ms < FAST_ANSWER_CLAIM_MS and server_gap_ms < FAST_ANSWER_SERVER_MS
