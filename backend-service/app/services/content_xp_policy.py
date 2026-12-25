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

# One budget across every content award, quizzes included, in awards *and* base XP.
# A steady reader earns a chunk every 5 minutes (3 awards / 15 XP per 15 min, 12 /
# 60 per hour); the slack is latency plus one quiz (up to 25) and one milestone (up
# to 20). The count stops a stream of unverifiable chunks; the XP sum stops the
# dearest award (a 20 XP milestone) being sent in every slot the count leaves.
CONTENT_BUDGET: tuple[tuple[timedelta, int, int], ...] = (
    # (window, max awards, max base XP)
    (timedelta(minutes=15), 4, 45),
    (timedelta(minutes=60), 16, 120),
)

# A milestone pays only after reading time on the same book was paid: 10 minutes
# for 50%, 20 (and the 50% milestone) for 100%. Low on purpose, so a short graded
# reader still earns it; the budget bounds the rate.
MILESTONE_MIN_CHUNKS = {"50": 2, "100": 4}

# The book ids the library mints: Gutendex and Open Library. Nothing else is a book,
# and neither shape can carry a LIKE wildcard.
BOOK_ID = r"gutenberg-\d{1,7}|ol-OL\d{1,10}W"

_CHUNK_DETAIL = {
    "news": "reading_time",
    "book": "reading_time",
    "youtube": "video_watch",
    "podcast": "listening_time",
}
_CHUNK = re.compile(r"^(?P<content>\S{1,90}):(?P<index>\d{1,5})$")
_MILESTONE = re.compile(rf"^book_milestone_(?P<book>{BOOK_ID})_(?P<pct>50|100)pct$")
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
    if source_id.startswith("book_milestone_") and not milestone:
        raise UnknownContentAward("This is not a book in the library.")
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
    """Whether one more content award worth `xp` base XP would exceed a budget window.

    Call while holding the user lock (`lock_reward_user`), or two concurrent
    requests could both see room for one more.
    """
    now = now or datetime.now(timezone.utc)
    for window, max_awards, max_xp in CONTENT_BUDGET:
        awards, used = (
            await db.execute(
                select(
                    func.count(XPTransaction.id),
                    func.coalesce(func.sum(XPTransaction.base_amount), 0),
                ).where(
                    XPTransaction.user_id == user_id,
                    XPTransaction.source.in_(CONTENT_SOURCES),
                    XPTransaction.created_at >= now - window,
                )
            )
        ).one()
        if (awards or 0) >= max_awards or int(used or 0) + xp > max_xp:
            return True
    return False


def _like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def milestone_source_id(book_id: str, pct: str) -> str:
    return f"book_milestone_{book_id}_{pct}pct"


async def milestone_reached(db: AsyncSession, user_id: uuid.UUID, award: ContentAward) -> bool:
    """A milestone needs paid reading chunks on that book; 100% also needs 50% paid."""
    if award.book_id is None or award.milestone_pct is None:
        return True
    chunks = await db.scalar(
        select(func.count(XPTransaction.id)).where(
            XPTransaction.user_id == user_id,
            XPTransaction.source == "book",
            XPTransaction.source_id.like(f"read:{_like_literal(award.book_id)}:%", escape="\\"),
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
