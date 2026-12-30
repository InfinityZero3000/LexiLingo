"""Grading for News and Book quizzes. The answer key never leaves the server."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.content_quiz import ContentQuizAttempt
from app.models.user import User
from app.services.exercise_evidence import record_exercise_results_best_effort
from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType
from app.services.api_cache_service import APICacheService
from app.services.content_quiz import BOOK_QUIZ_PREFIX, NEWS_QUIZ_PREFIX, quiz_xp
from app.services.achievement_checker_service import unlock_after_activity
from app.services.content_xp_policy import content_budget_exhausted
from app.services.xp_service import (
    award_xp_transaction,
    invalidate_reward_caches,
    lock_reward_user,
    record_xp_reward,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/content-quiz", tags=["Content Quiz"])

_SKILL_BY_TYPE = {"vocabulary": SkillType.VOCABULARY, "grammar": SkillType.GRAMMAR}


class QuizAnswerRequest(BaseModel):
    quiz_key: str = Field(..., max_length=200)
    question_id: str = Field(..., max_length=200)
    selected_index: int = Field(..., ge=0, le=9)


class QuizCompleteRequest(BaseModel):
    quiz_key: str = Field(..., max_length=200)
    # Answers not yet sent one by one (the news quiz sends them all here).
    answers: dict[str, int] = Field(default_factory=dict, max_length=20)
    # Older apps also send `cefr_level`; extra fields are ignored, never trusted.


async def _quiz(db: AsyncSession, quiz_key: str) -> dict[str, Any]:
    if not quiz_key.startswith((NEWS_QUIZ_PREFIX, BOOK_QUIZ_PREFIX)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown quiz")
    quiz = await APICacheService(db).peek(quiz_key)
    if not quiz or "award" not in quiz:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quiz expired; reload it")
    return quiz


async def _attempt(db: AsyncSession, user: User, quiz_key: str) -> ContentQuizAttempt:
    query = (
        select(ContentQuizAttempt)
        .where(ContentQuizAttempt.user_id == user.id, ContentQuizAttempt.quiz_key == quiz_key)
        .with_for_update()
    )
    attempt = (await db.execute(query)).scalar_one_or_none()
    if attempt is not None:
        return attempt
    try:
        async with db.begin_nested():
            attempt = ContentQuizAttempt(user_id=user.id, quiz_key=quiz_key, answers={})
            db.add(attempt)
    except IntegrityError:  # a concurrent first answer created it
        attempt = (await db.execute(query)).scalar_one()
    return attempt


def _result(question: dict[str, Any], selected: Optional[int]) -> dict[str, Any]:
    return {
        "question_id": str(question["id"]),
        "selected_index": selected,
        "correct": selected == question["correct_index"],
        "correct_index": question["correct_index"],
        "explanation": question.get("explanation", ""),
    }


def _record(attempt: ContentQuizAttempt, question: dict[str, Any], selected: int) -> int:
    """First answer wins: it has been graded, and a second would be a look-up."""
    qid = str(question["id"])
    answers = dict(attempt.answers or {})
    if qid not in answers and 0 <= selected < len(question.get("options") or []):
        answers[qid] = selected
        attempt.answers = answers
    return answers.get(qid, selected)


@router.post("/answer")
async def answer_question(
    body: QuizAnswerRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    quiz = await _quiz(db, body.quiz_key)
    question = next((q for q in quiz["questions"] if str(q["id"]) == body.question_id), None)
    if question is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown question")
    # An index that names no option is never recorded, so replying with the
    # graded result would hand the key out for nothing.
    if body.selected_index >= len(question.get("options") or []):
        raise HTTPException(422, "No such option")
    attempt = await _attempt(db, current_user, body.quiz_key)
    selected = _record(attempt, question, body.selected_index)
    await db.commit()
    return _result(question, selected)


@router.post("/complete")
async def complete_quiz(
    body: QuizCompleteRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    quiz = await _quiz(db, body.quiz_key)
    questions = quiz["questions"]
    # User lock first: inserting the attempt row takes a key lock on the user,
    # and taking FOR UPDATE after it could deadlock two concurrent completions.
    await lock_reward_user(db, current_user)
    attempt = await _attempt(db, current_user, body.quiz_key)
    award = quiz["award"]
    first_completion = attempt.completed_at is None

    if first_completion:
        by_id = {str(q["id"]): q for q in questions}
        for qid, selected in body.answers.items():
            if qid in by_id:
                _record(attempt, by_id[qid], selected)
    answers = attempt.answers or {}
    results = [_result(q, answers.get(str(q["id"]))) for q in questions]
    correct = sum(r["correct"] for r in results)

    xp_reason = None
    if first_completion:
        xp = quiz_xp(int(quiz.get("xp_reward") or 0), correct, len(questions))
        # Quiz ids come from the client, so a quiz shares the content budget
        # with reading time: graded, but not paid faster than reading.
        if xp and await content_budget_exhausted(db, current_user.id, xp):
            xp, xp_reason = 0, "content_budget"
            try:
                # A 0 XP ledger row: the quest and badge readers count these rows,
                # and the completion is real even if it is not paid.
                async with db.begin_nested():
                    await record_xp_reward(
                        db=db, user=current_user, source=award["source"], amount=0,
                        source_id=award["source_id"], source_detail=award["source_detail"],
                    )
            except HTTPException as exc:
                if exc.status_code != status.HTTP_409_CONFLICT:
                    raise
        if xp:
            try:
                async with db.begin_nested():
                    paid = await award_xp_transaction(
                        db=db, user=current_user, source=award["source"], base_xp=xp,
                        source_id=award["source_id"], source_detail=award["source_detail"],
                        commit=False,
                    )
                attempt.xp_awarded = paid.xp_awarded
            except HTTPException as exc:
                if exc.status_code != status.HTTP_409_CONFLICT:
                    raise
                # This article or section was already paid (another excerpt).
        attempt.completed_at = datetime.now(UTC)
        await db.commit()
        await invalidate_reward_caches(current_user.id)
        await unlock_after_activity(db, current_user.id)
        await _record_quiz_activity(db, current_user, award, questions, answers)
        # A failed evidence write rolls back and expires the attempt; read the
        # committed value from the row again.
        await db.refresh(attempt)

    return {
        "score": correct,
        "total": len(questions),
        "xp_awarded": attempt.xp_awarded,
        "already_completed": not first_completion,
        "xp_reason": xp_reason,
        "results": results,
    }


async def _record_quiz_activity(
    db: AsyncSession,
    user: User,
    award: dict[str, Any],
    questions: list[dict[str, Any]],
    answers: dict[str, int],
) -> None:
    """Attempts for the daily rollup only: the quiz types are in UNVERIFIED_EXERCISE_TYPES."""
    # Activity reads no difficulty; the schema needs one, so it is the learner's
    # own working level, never a level the client sends.
    level = (user.level or "B1").upper()
    if level not in ProficiencyLevel.__members__:
        level = "B1"
    evidence = [
        ExerciseResult(
            exercise_type=award["exercise_type"],
            skill=_SKILL_BY_TYPE.get(str(q.get("type", "")).lower(), SkillType.READING),
            difficulty_level=ProficiencyLevel(level),
            is_correct=answers[str(q["id"])] == q["correct_index"],
            score=100.0 if answers[str(q["id"])] == q["correct_index"] else 0.0,
        )
        for q in questions
        if str(q["id"]) in answers  # an unanswered question is not evidence
    ]
    if not evidence:
        return
    # Best-effort: the grade and XP are committed by now.
    await record_exercise_results_best_effort(db, user, evidence)
