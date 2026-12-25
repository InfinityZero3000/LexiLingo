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

# One budget of base XP across every content award, quizzes included. It counts
# XP, not awards: counting awards let a script pick the dearest one (a 20 XP
# milestone) sixteen times an hour. A steady reader earns 15 XP per 15 min and
# 60 per hour from chunks; the rest is slack for latency plus one quiz (up to 25)
# or milestone (up to 20) in the same window.
CONTENT_BUDGET: tuple[tuple[timedelta, int], ...] = (
    (timedelta(minutes=15), 60),
    (timedelta(minutes=60), 240),
)

# A milestone pays only after this much reading time on the same book was paid.
# No book length is known server-side, so these are 30 and 60 minutes of chunks.
MILESTONE_MIN_CHUNKS = {"50": 6, "100": 12}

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
    book_id: str | None = None
    milestone_pct: str | None = None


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
        return ContentAward(MILESTONE_XP[pct], detail, None, milestone["book"], pct)
    if _CHUNK.match(source_id):
        return ContentAward(CHUNK_XP, _CHUNK_DETAIL[source], CHUNK_SECONDS)
    if source == "podcast" and _GUID.match(source_id):
        return ContentAward(LEGACY_PODCAST_XP, "podcast_complete", CHUNK_SECONDS)
    raise UnknownContentAward("This source_id is not a content award.")


async def content_budget_exhausted(
    db: AsyncSession, user_id: uuid.UUID, xp: int, now: datetime | None = None
) -> bool:
    """Whether paying `xp` more base content XP now would exceed a budget window.

    Call while holding the user lock (`lock_reward_user`), or two concurrent
    requests could both see room for one more.
    """
    now = now or datetime.now(timezone.utc)
    for window, limit in CONTENT_BUDGET:
        used = await db.scalar(
            select(func.coalesce(func.sum(XPTransaction.base_amount), 0)).where(
                XPTransaction.user_id == user_id,
                XPTransaction.source.in_(CONTENT_SOURCES),
                XPTransaction.created_at >= now - window,
            )
        )
        if int(used or 0) + xp > limit:
            return True
    return False


def milestone_source_id(book_id: str, pct: str) -> str:
    return f"book_milestone_{book_id}_{pct}pct"


async def milestone_reached(db: AsyncSession, user_id: uuid.UUID, award: ContentAward) -> bool:
    """A milestone needs paid reading chunks on that book; 100% also needs 50% paid."""
    if award.book_id is None or award.milestone_pct is None:
        return True
    # BOOK_ID admits only [A-Za-z0-9-], so the id carries no LIKE wildcard.
    chunks = await db.scalar(
        select(func.count(XPTransaction.id)).where(
            XPTransaction.user_id == user_id,
            XPTransaction.source == "book",
            XPTransaction.source_id.like(f"read:{award.book_id}:%"),
            XPTransaction.base_amount > 0,
        )
    )
    if (chunks or 0) < MILESTONE_MIN_CHUNKS[award.milestone_pct]:
        return False
    if award.milestone_pct == "100":
        half = await db.scalar(
            select(func.count(XPTransaction.id)).where(
                XPTransaction.user_id == user_id,
                XPTransaction.source == "book",
                XPTransaction.source_id == milestone_source_id(award.book_id, "50"),
            )
        )
        return bool(half)
    return True
