"""What content XP is worth, and how fast it may be earned.

Every `/xp/award` source is content the server cannot watch being consumed, so
the client only says *what* happened; the server decides the amount and refuses
anything faster than a person could read, watch or listen. There is no daily
cap: a learner who reads for ten hours earns for ten hours.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.games import XPTransaction

CONTENT_SOURCES: frozenset[str] = frozenset({"news", "youtube", "podcast", "book"})

# ContentTimeTracker reports whole 5-minute chunks of active time worth 5 XP.
CHUNK_SECONDS = 300
CHUNK_XP = 5
MILESTONE_XP = {"50": 10, "100": 20}
# Installed apps still send one podcast award per episode at 80% played; it is
# paid like one chunk, whatever duration it claims.
LEGACY_PODCAST_XP = 5

# One budget across every content award, quizzes included. A real learner earns
# a chunk every 5 minutes at most (3 per 15 min, 12 per hour) plus the odd quiz or
# milestone; one slot of slack each, or request latency would refuse a steady reader.
CONTENT_BUDGET: tuple[tuple[timedelta, int], ...] = (
    (timedelta(minutes=15), 4),
    (timedelta(minutes=60), 16),
)

_CHUNK_DETAIL = {
    "news": "reading_time",
    "book": "reading_time",
    "youtube": "video_watch",
    "podcast": "listening_time",
}
_CHUNK = re.compile(r"^(?P<content>\S{1,90}):(?P<index>\d{1,5})$")
_MILESTONE = re.compile(r"^book_milestone_(?P<book>\S{1,70})_(?P<pct>50|100)pct$")
_GUID = re.compile(r"^\S{1,100}$")


@dataclass(frozen=True)
class ContentAward:
    base_xp: int
    source_detail: str
    duration_seconds: int | None


class UnknownContentAward(ValueError):
    """The source_id does not name a content award the server prices."""


def price_content_award(source: str, source_id: str | None) -> ContentAward:
    """Server-side price of one content award; raises UnknownContentAward."""
    if source not in CONTENT_SOURCES or not source_id:
        raise UnknownContentAward("A content award needs a source and its source_id.")
    milestone = _MILESTONE.match(source_id)
    if milestone:
        if source != "book":
            raise UnknownContentAward("Only books have reading milestones.")
        pct = milestone["pct"]
        detail = "reading_complete" if pct == "100" else "reading_50pct"
        return ContentAward(MILESTONE_XP[pct], detail, None)
    if _CHUNK.match(source_id):
        return ContentAward(CHUNK_XP, _CHUNK_DETAIL[source], CHUNK_SECONDS)
    if source == "podcast" and _GUID.match(source_id):
        return ContentAward(LEGACY_PODCAST_XP, "podcast_complete", CHUNK_SECONDS)
    raise UnknownContentAward("This source_id is not a content award.")


async def content_budget_exhausted(
    db: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> bool:
    """Whether the user has used every content award the budget allows right now.

    Call while holding the user lock (`lock_reward_user`), or two concurrent
    requests could both see room for one more.
    """
    now = now or datetime.now(timezone.utc)
    for window, limit in CONTENT_BUDGET:
        used = await db.scalar(
            select(func.count(XPTransaction.id)).where(
                XPTransaction.user_id == user_id,
                XPTransaction.source.in_(CONTENT_SOURCES),
                XPTransaction.created_at >= now - window,
            )
        )
        if (used or 0) >= limit:
            return True
    return False
