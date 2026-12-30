"""Background grading of IELTS Writing and Speaking, and its recovery after a restart."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.ai_service_client import grade_ielts_submission
from app.core.database import AsyncSessionLocal, release_read_transaction
from app.models.ielts import IeltsAttempt, IeltsGrading, IeltsTest
from app.services.achievement_checker_service import unlock_after_activity
from app.services.ielts_service import (
    compute_overall,
    iter_productive_parts,
    speaking_band_from_parts,
    writing_band_from_tasks,
)

logger = logging.getLogger(__name__)

# Older than any grading still running in the API process that took the submit.
GRADING_STALE_AFTER = timedelta(minutes=15)
# Past this the learner has moved on; do not spend quota on it.
GIVE_UP_AFTER = timedelta(days=3)
SWEEP_BATCH = 5
# The worker has one thread; start no further attempt after this.
SWEEP_BUDGET_SECONDS = 300


async def grade_productive(attempt_id: UUID) -> None:
    """Grade every pending Writing/Speaking row, then finalise the attempt.

    Runs on its own session: the request that scheduled it has already
    returned and its session is closed.
    """
    async with AsyncSessionLocal() as db:
        await grade_attempt(db, attempt_id)


async def grade_attempt(db: AsyncSession, attempt_id: UUID) -> None:
    attempt = await db.get(IeltsAttempt, attempt_id)
    if attempt is None:
        return
    test = await db.get(IeltsTest, attempt.test_id)
    content = (test.content or {}) if test else {}
    prompts = {part.get("part_key"): part for _, part in iter_productive_parts(content)}

    result = await db.execute(
        select(IeltsGrading).where(
            IeltsGrading.attempt_id == attempt_id, IeltsGrading.status == "pending"
        )
    )
    pending = result.scalars().all()
    # The first LLM call can take a minute; later parts start after the commit below.
    await release_read_transaction(db)
    for grading in pending:
        part = prompts.get(grading.part_key) or {}
        graded = await grade_ielts_submission(
            skill=grading.skill,
            part_key=grading.part_key,
            task_prompt=str(part.get("prompt") or part.get("cue_card") or ""),
            answer_text=grading.submission_text or "",
            test_type=(test.test_type if test else "academic"),
        )
        if graded is None:
            grading.status = "failed"
            grading.error_detail = "Grader unavailable"
        else:
            grading.criteria_scores = graded.get("criteria")
            grading.band = graded.get("band")
            grading.feedback = graded.get("feedback")
            grading.word_count = int(graded.get("word_count") or 0)
            grading.grader_version = graded.get("grader_version")
            grading.status = "graded"
            grading.graded_at = datetime.now(timezone.utc)
        # Per part: a restart keeps what was already graded and paid for.
        await db.commit()

    await finalize_bands(db, attempt_id)


async def finalize_bands(db: AsyncSession, attempt_id: UUID) -> None:
    attempt = await db.get(IeltsAttempt, attempt_id)
    if attempt is None:
        return
    result = await db.execute(
        select(IeltsGrading).where(IeltsGrading.attempt_id == attempt_id)
    )
    gradings = result.scalars().all()

    writing = {
        g.part_key: float(g.band)
        for g in gradings
        if g.skill == "writing" and g.band is not None
    }
    speaking = {
        g.part_key: float(g.band)
        for g in gradings
        if g.skill == "speaking" and g.band is not None
    }
    attempt.writing_band = writing_band_from_tasks(writing)
    attempt.speaking_band = speaking_band_from_parts(speaking)

    bands = {
        "listening": float(attempt.listening_band) if attempt.listening_band is not None else None,
        "reading": float(attempt.reading_band) if attempt.reading_band is not None else None,
        "writing": attempt.writing_band,
        "speaking": attempt.speaking_band,
    }
    attempt.overall_band = compute_overall(bands, attempt.skill_scope)

    still_pending = any(g.status == "pending" for g in gradings)
    if not still_pending:
        attempt.status = "graded"
        attempt.graded_at = datetime.now(timezone.utc)
    await db.commit()
    if not still_pending:
        await unlock_after_activity(db, attempt.user_id)


async def sweep_stuck_attempts(db: AsyncSession, now: datetime | None = None) -> int:
    """Finish submitted attempts whose background grading died with its process."""
    now = now or datetime.now(timezone.utc)
    attempts = (
        await db.execute(
            select(IeltsAttempt.id, IeltsAttempt.submitted_at)
            .where(
                IeltsAttempt.status == "submitted",
                IeltsAttempt.submitted_at < now - GRADING_STALE_AFTER,
            )
            .order_by(IeltsAttempt.submitted_at)
            .limit(SWEEP_BATCH)
        )
    ).all()
    finished = 0
    stop_at = time.monotonic() + SWEEP_BUDGET_SECONDS
    for attempt_id, submitted_at in attempts:
        if time.monotonic() > stop_at:
            break
        try:
            if submitted_at > now - GIVE_UP_AFTER:
                await grade_attempt(db, attempt_id)
            else:
                await _close_ungraded(db, attempt_id)
        except Exception:
            logger.exception("IELTS attempt %s could not be graded", attempt_id)
            await db.rollback()
            # Closed, or it would be first in line and paid for again on every sweep.
            await _close_ungraded(db, attempt_id)
        finished += 1
    if finished:
        logger.warning("Finished %d IELTS attempts left ungraded by a restart", finished)
    return finished


async def _close_ungraded(db: AsyncSession, attempt_id: UUID) -> None:
    await db.execute(
        update(IeltsGrading)
        .where(IeltsGrading.attempt_id == attempt_id, IeltsGrading.status == "pending")
        .values(status="failed", error_detail="Grading was interrupted")
    )
    await finalize_bands(db, attempt_id)
