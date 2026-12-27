"""Learner facts several bootstrap sections need, read once per request.

Sharing is on only inside `shared_facts`; anywhere else every read goes to the database.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import release_read_transaction
from app.models.progress import Streak
from app.services.lessons_completed import count_completed_lessons

_KEY = "shared_facts"


@dataclass(frozen=True)
class StreakFacts:
    """Plain values, so a rollback cannot expire what a later reader holds."""

    current_streak: int
    longest_streak: int
    last_activity_date: date | None


def _facts(db: AsyncSession) -> dict[tuple[str, uuid.UUID], Any] | None:
    info = getattr(db, "info", None)
    return info.get(_KEY) if isinstance(info, dict) else None


@contextmanager
def shared_facts(db: AsyncSession) -> Iterator[None]:
    db.info[_KEY] = {}
    try:
        yield
    finally:
        db.info.pop(_KEY, None)


def forget_shared_facts(db: AsyncSession) -> None:
    facts = _facts(db)
    if facts is not None:
        facts.clear()


def remember_streak(db: AsyncSession, user_id: uuid.UUID, streak: Streak | None) -> StreakFacts | None:
    value = (
        StreakFacts(streak.current_streak, streak.longest_streak, streak.last_activity_date)
        if streak is not None
        else None
    )
    facts = _facts(db)
    if facts is not None:
        facts["streak", user_id] = value
    return value


async def read_streak(db: AsyncSession, user_id: uuid.UUID) -> StreakFacts | None:
    facts = _facts(db)
    if facts is not None and ("streak", user_id) in facts:
        return facts["streak", user_id]
    result = await db.execute(select(Streak).where(Streak.user_id == user_id))
    return remember_streak(db, user_id, result.scalar_one_or_none())


async def read_completed_lessons(db: AsyncSession, user_id: uuid.UUID) -> int:
    facts = _facts(db)
    if facts is not None and ("lessons", user_id) in facts:
        return facts["lessons", user_id]
    count = await count_completed_lessons(db, user_id)
    if facts is not None:
        facts["lessons", user_id] = count
    return count


async def release_after_read(db: AsyncSession) -> None:
    """For a route's last read. Inside bootstrap the next section reads at once, so it keeps the transaction."""
    if _facts(db) is None:
        await release_read_transaction(db)
