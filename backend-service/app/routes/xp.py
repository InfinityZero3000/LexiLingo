"""
XP API Routes — XP Award, Profile, and Leaderboard
Phase 3: English Games + XP System

Endpoints:
- POST /api/xp/award    — Validate and award XP with anti-cheat
- GET  /api/xp/profile  — User XP, level, streak, recent history
- GET  /api/xp/leaderboard — Weekly top users
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.achievement_checker_service import unlock_after_activity
from app.services.content_quiz import QUIZ_ONLY_DETAILS
from app.core.refusal import refusal
from app.schemas.common import ErrorCodes
from app.services.book_catalog import book_exists
from app.services.content_xp_policy import (
    UnknownContentAward,
    content_budget_exhausted,
    milestone_reached,
    price_content_award,
)
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.models.progress import Streak
from app.models.games import XPTransaction
from app.services.level_service import get_numeric_level_progress
from app.services.xp_service import (
    SERVER_ONLY_SOURCES,
    award_xp_transaction,
    capped_duration_seconds,
    get_daily_activity_xp,
    get_streak_days,
    lock_reward_user,
)
from app.crud.gamification import LeaderboardCRUD
from app.crud.leaderboard import competition_ranks
from app.models.gamification import LeaderboardEntry

router = APIRouter(prefix="/xp", tags=["XP System"])

# ── Constants ────────────────────────────────────────────────────────────────

MIN_GAME_DURATION = 5       # Minimum seconds for a valid game (anti-cheat)


# ── Request / Response Schemas ────────────────────────────────────────────────

class XPAwardRequest(BaseModel):
    source: str = Field(..., description="XP source: game|news|youtube|podcast|book|lesson")
    base_xp: int = Field(..., ge=1, le=200, description="Base XP before multipliers")
    source_id: Optional[str] = Field(
        None, max_length=100, description="What was consumed: read:<id>:<chunk>, <videoId>:<chunk>, book_milestone_<id>_50pct"
    )
    source_detail: Optional[str] = Field(None, max_length=100, description="Ignored: the server sets it")
    duration_seconds: Optional[int] = Field(None, ge=0, description="Time spent (seconds)")
    score: Optional[int] = Field(None, description="Score if applicable (e.g. correct answers)")
    total_questions: Optional[int] = Field(None)


class XPAwardResponse(BaseModel):
    xp_awarded: int
    base_xp: int
    multiplier: float
    new_total_xp: int
    daily_xp_today: int
    daily_cap_remaining: int | None = None
    leveled_up: bool
    old_level: int
    new_level: int
    current_xp_in_level: int
    level_progress_percent: float
    xp_for_next_level: int
    streak_days: int
    message: str


class XPProfileResponse(BaseModel):
    user_id: str
    total_xp: int
    numeric_level: int
    level_progress_percent: float
    xp_for_next_level: int
    current_xp_in_level: int
    daily_xp_today: int
    daily_cap_remaining: int | None = None
    streak_days: int
    best_streak: int
    recent_transactions: list


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _get_streak_days(user_id: uuid.UUID, db: AsyncSession) -> int:
    """Get current streak days for a user."""
    return await get_streak_days(user_id, db)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/award", response_model=XPAwardResponse)
async def award_xp(
    body: XPAwardRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Award content XP (news, YouTube, podcast, book) the client reports.

    The server prices the award from its `source_id` and caps how fast content
    XP accrues (`content_xp_policy.CONTENT_BUDGET`); the client's `base_xp` and
    `source_detail` are ignored. Games, lessons and quizzes pay elsewhere.
    """
    if body.source in SERVER_ONLY_SOURCES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Game XP must be awarded through a completed game session."
                if body.source == "game"
                else f"{body.source.capitalize()} XP is awarded by the server."
            ),
        )

    if body.source_detail in QUIZ_ONLY_DETAILS:
        # The quiz is graded on the server now (/content-quiz), which also
        # pays it; a client claim here would complete the quiz quest unread.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Quiz XP is awarded when the quiz is graded.",
        )

    # Every source left here is content: the client says what it consumed, the
    # server prices it and refuses anything faster than real reading time.
    try:
        award = price_content_award(body.source, body.source_id)
    except UnknownContentAward as exc:
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
            {"reason": "unknown_content_award"},
            code=ErrorCodes.VALIDATION_ERROR,
        ) from None
    # Asked before the user lock: it may call the book catalog upstream. An
    # unreachable catalog is not proof of a fake id; the chunk check still holds.
    if award.book_id is not None and await book_exists(award.book_id) is False:
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This book is not in the library.",
            {"reason": "unknown_book"},
            code=ErrorCodes.VALIDATION_ERROR,
        )
    user = await lock_reward_user(db, current_user)
    if not await milestone_reached(db, user.id, award):
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Keep reading: this milestone counts once enough reading time is recorded.",
            {"reason": "milestone_not_reached"},
            code=ErrorCodes.VALIDATION_ERROR,
        )
    if await content_budget_exhausted(db, user.id, award.base_xp):
        raise refusal(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Content XP is earned at reading speed. Try again in a few minutes.",
            {"reason": "content_budget"},
        )
    result = await award_xp_transaction(
        db=db,
        user=user,
        source=body.source,
        base_xp=award.base_xp,
        source_id=body.source_id,
        source_detail=award.source_detail,
        duration_seconds=award.duration_seconds,
        streak_loader=_get_streak_days,
    )
    await unlock_after_activity(db, current_user.id)
    return XPAwardResponse(**result.to_dict())


@router.get("/profile", response_model=XPProfileResponse)
async def get_xp_profile(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get detailed XP profile for the current user.
    Includes level progress, daily status, streak, and recent transaction history.
    """
    user_id = current_user.id
    total_xp = current_user.total_xp or 0

    level_info = get_numeric_level_progress(total_xp)
    streak_days = await _get_streak_days(user_id, db)

    # Best streak
    streak_result = await db.execute(
        select(Streak).where(Streak.user_id == user_id)
    )
    streak_obj = streak_result.scalar_one_or_none()
    best_streak = streak_obj.longest_streak if streak_obj else 0

    # Recent XP transactions (last 20)
    tx_result = await db.execute(
        select(XPTransaction)
        .where(XPTransaction.user_id == user_id)
        .order_by(XPTransaction.created_at.desc())
        .limit(20)
    )
    transactions = tx_result.scalars().all()
    recent = [
        {
            "id": str(t.id),
            "amount": t.amount,
            "source": t.source,
            "source_detail": t.source_detail,
            "duration_seconds": t.duration_seconds,
            "leveled_up": t.leveled_up,
            "created_at": t.created_at.isoformat(),
        }
        for t in transactions
    ]

    return XPProfileResponse(
        user_id=str(user_id),
        total_xp=total_xp,
        numeric_level=level_info.numeric_level,
        level_progress_percent=level_info.level_progress_percent,
        xp_for_next_level=level_info.xp_for_next_level,
        current_xp_in_level=level_info.current_xp_in_level,
        daily_xp_today=await get_daily_activity_xp(user_id, db),
        daily_cap_remaining=None,
        streak_days=streak_days,
        best_streak=best_streak,
        recent_transactions=recent,
    )


# Which content sources report how long the learner spent.
#
# All four do now. Reading was the last gap: the article screen and the reader
# report time the same way the players do, counting only while the learner is in
# the foreground and something happened recently (`ContentTimeTracker` on the
# client). A source left at False here would have its real minutes hidden by the
# UI, so this must follow what the clients actually send.
CONTENT_SOURCE_TRACKS_MINUTES: dict[str, bool] = {
    "youtube": True,
    "podcast": True,
    "news": True,
    "book": True,
}
CONTENT_SOURCES: tuple[str, ...] = tuple(CONTENT_SOURCE_TRACKS_MINUTES)


class ContentSourceActivity(BaseModel):
    source: str
    sessions: int = Field(..., description="Awarded activities in the window")
    minutes: int = Field(..., description="Reported time, capped per activity")
    tracks_minutes: bool = Field(
        ...,
        description="False means this source is credited per activity, not by time",
    )
    xp_earned: int
    last_active_at: Optional[str] = None


class ContentActivityResponse(BaseModel):
    days: int
    since: str
    total_minutes: int
    total_sessions: int
    total_xp: int
    by_source: list[ContentSourceActivity]


@router.get("/content-activity", response_model=ContentActivityResponse)
async def get_content_activity(
    days: int = Query(7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What this learner got credited for on the library/podcast/video/news surfaces.

    Read straight off `XPTransaction`, the immutable row each award already
    writes — so what a learner is shown here is exactly what the system counted,
    and a missing entry is evidence the activity never registered rather than a
    reporting gap. Every content source is listed even at zero, so "nothing was
    recorded" is visible instead of absent.

    `minutes` applies the same per-activity ceiling the daily quests use: the
    duration is reported by the client and nothing verifies it.
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    capped_seconds = capped_duration_seconds()

    result = await db.execute(
        select(
            XPTransaction.source,
            func.count(XPTransaction.id),
            func.coalesce(func.sum(capped_seconds), 0),
            func.coalesce(func.sum(XPTransaction.amount), 0),
            func.max(XPTransaction.created_at),
        )
        .where(
            XPTransaction.user_id == current_user.id,
            XPTransaction.source.in_(CONTENT_SOURCES),
            XPTransaction.created_at >= since,
        )
        .group_by(XPTransaction.source)
    )
    rows = {
        source: (sessions, seconds, xp, last)
        for source, sessions, seconds, xp, last in result.all()
    }

    by_source = [
        ContentSourceActivity(
            source=source,
            sessions=rows.get(source, (0, 0, 0, None))[0],
            minutes=int(rows.get(source, (0, 0, 0, None))[1] or 0) // 60,
            tracks_minutes=CONTENT_SOURCE_TRACKS_MINUTES[source],
            xp_earned=int(rows.get(source, (0, 0, 0, None))[2] or 0),
            last_active_at=(
                rows[source][3].isoformat()
                if source in rows and rows[source][3] is not None
                else None
            ),
        )
        for source in CONTENT_SOURCES
    ]

    return ContentActivityResponse(
        days=days,
        since=since.isoformat(),
        total_minutes=sum(s.minutes for s in by_source),
        total_sessions=sum(s.sessions for s in by_source),
        total_xp=sum(s.xp_earned for s in by_source),
        by_source=by_source,
    )


@router.get("/leaderboard")
async def get_leaderboard(
    limit: int = Query(20, ge=1, le=100, description="Max entries to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Weekly XP leaderboard across all leagues, read from `LeaderboardEntry`
    (the same rows the league board uses). Also returns the caller's rank.
    """
    week_start, _ = LeaderboardCRUD.get_current_week_range()

    # One row per user per week (`record_daily_activity` is the only writer), so
    # this reads active users, not every ledger row of the week.
    result = await db.execute(
        select(User, LeaderboardEntry.xp_earned)
        .join(LeaderboardEntry, LeaderboardEntry.user_id == User.id)
        .where(
            LeaderboardEntry.week_start == week_start,
            LeaderboardEntry.xp_earned > 0,
            User.is_active.is_(True),
        )
        .order_by(
            LeaderboardEntry.xp_earned.desc(),
            User.total_xp.desc().nullslast(),
            User.username,
        )
        .limit(limit)
    )
    rows = result.all()

    ranks = competition_ranks([int(xp or 0) for _, xp in rows])
    entries = [
        {
            "rank": rank,
            "user_id": str(user.id),
            "username": user.username,
            "display_name": user.display_name or user.username,
            "total_xp": user.total_xp or 0,
            "numeric_level": user.numeric_level or 1,
            "weekly_xp": int(xp or 0),
        }
        for rank, (user, xp) in zip(ranks, rows)
    ]

    own = await db.execute(
        select(LeaderboardEntry.xp_earned).where(
            LeaderboardEntry.user_id == current_user.id,
            LeaderboardEntry.week_start == week_start,
        )
    )
    current_weekly_xp = int(own.scalar() or 0)

    ahead = await db.execute(
        select(func.count())
        .select_from(LeaderboardEntry)
        .join(User, User.id == LeaderboardEntry.user_id)
        .where(
            LeaderboardEntry.week_start == week_start,
            LeaderboardEntry.xp_earned > current_weekly_xp,
            User.is_active.is_(True),
        )
    )
    user_rank = int(ahead.scalar() or 0) + 1

    return {
        "entries": entries,
        "current_user": {
            "user_id": str(current_user.id),
            "username": current_user.username,
            "display_name": current_user.display_name or current_user.username,
            "total_xp": current_user.total_xp or 0,
            "numeric_level": current_user.numeric_level or 1,
            "weekly_xp": current_weekly_xp,
            "rank": user_rank,
        },
        "week_start": week_start.isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "overall",
    }
