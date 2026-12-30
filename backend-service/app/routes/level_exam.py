"""CEFR promotion exam: the only way a learner's certified level goes up after placement.

Thin: every rule lives in `level_exam_service` (open_sitting, close_sitting, the views).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.refusal import refusal
from app.models.proficiency import LevelExamAttempt
from app.models.user import User
from app.services import level_exam_service as exam
from app.services.achievement_checker_service import unlock_after_activity
from app.services.cefr_level_service import publish_level_change

router = APIRouter(prefix="/proficiency/level-exam", tags=["proficiency"])


class ExamSubmission(BaseModel):
    # question id -> chosen option text (or its index)
    answers: dict[str, str | int] = Field(default_factory=dict)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found")


async def _refused(db: AsyncSession, error: exam.SittingRefused) -> HTTPException:
    # Commit, not roll back: an expiry is a write the refusal reports.
    await db.commit()
    return refusal(error.status_code, str(error), error.details)


@router.get("/eligibility", response_model=dict)
async def get_eligibility(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Whether the learner may sit the exam now: ready, in_progress, cooldown,
    no_questions, pool_exhausted or max_level."""
    result = await exam.eligibility(db, current_user)
    await db.commit()
    return result


@router.post("/start", response_model=dict)
async def start_exam(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Open a sitting, or resume the one already open (a reload keeps its paper)."""
    try:
        attempt = await exam.open_sitting(db, current_user, datetime.now(UTC))
    except exam.SittingRefused as error:
        raise await _refused(db, error) from error
    await db.commit()
    return await exam.paper_view(db, attempt)


@router.post("/{attempt_id}/submit", response_model=dict)
async def submit_exam(
    attempt_id: UUID,
    submission: ExamSubmission,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Grade on the server. A second submit of the same sitting is 409; one after the
    deadline closes the sitting as expired (410)."""
    attempt = await exam.lock_sitting(db, current_user, attempt_id)
    if attempt is None:
        raise _not_found()
    if attempt.status != "in_progress":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam already closed")
    answers = {str(key): value for key, value in submission.answers.items()}
    try:
        outcome = await exam.close_sitting(db, current_user, attempt, answers, datetime.now(UTC))
    except exam.SittingRefused as error:
        raise await _refused(db, error) from error
    await db.commit()
    if not outcome.void:
        await publish_level_change(outcome.change)
        await unlock_after_activity(db, current_user.id)
    return exam.outcome_view(outcome, current_user)


@router.get("/{attempt_id}/result", response_model=dict)
async def get_exam_result(
    attempt_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """The closed paper, with answers and explanations for passed sections only."""
    attempt = await db.get(LevelExamAttempt, attempt_id)
    if attempt is None or attempt.user_id != current_user.id:
        raise _not_found()
    if attempt.status == "in_progress":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam still open")
    return await exam.review_view(db, attempt)
