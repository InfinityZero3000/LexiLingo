"""Learning-effectiveness study: opt-in, Pre/Post papers and practice for the practice arm."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_resource
from app.core.refusal import refusal
from app.models.user import User
from app.services.exercise_evidence import record_exercise_results_for_user
from app.services import learning_eval_service as study
from app.services.learning_eval_analysis import analyse, format_study_markdown
from app.services.learning_eval_campaign import campaign_payload
from app.services.learning_eval_report import export_rows, load_study

router = APIRouter(prefix="/learning-eval", tags=["learning-eval"])


class ConsentRequest(BaseModel):
    consent_version: str = Field(..., max_length=20)


class WithdrawRequest(BaseModel):
    # "stop": keep what was collected; "delete": erase it
    scope: Literal["stop", "delete"] = "stop"


class PaperSubmission(BaseModel):
    answers: dict[str, str | int] = Field(default_factory=dict)


class PracticeAnswer(BaseModel):
    item_id: str = Field(..., max_length=80)
    answer: str | None = Field(default=None, max_length=200)


def _now() -> datetime:
    return datetime.now(UTC)


async def _run(db: AsyncSession, work) -> Any:
    """Commit on success. A refusal rolls back, unless the refusal is itself the change (an expiry)."""
    try:
        result = await work()
    except study.StudyRefusal as exc:
        if exc.keep_writes:
            await db.commit()
        else:
            await db.rollback()
        raise refusal(exc.status_code, str(exc), exc.details) from exc
    await db.commit()
    return result


@router.get("/status", response_model=dict)
async def get_status(db: AsyncSession = Depends(get_db, scope="function"), current_user: User = Depends(get_current_user)):
    return await study.status(db, current_user, _now())


@router.post("/consent", response_model=dict)
async def give_consent(
    body: ConsentRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    now = _now()
    await _run(db, lambda: study.consent(db, current_user, body.consent_version, now))
    return await study.status(db, current_user, now)


@router.post("/withdraw", response_model=dict)
async def withdraw(
    body: WithdrawRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    now = _now()
    await _run(db, lambda: study.withdraw(db, current_user, body.scope, now))
    return await study.status(db, current_user, now)


@router.post("/{form}/start", response_model=dict)
async def start_paper(
    form: Literal["pre", "post"],
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    async def work():
        return study.paper_payload(await study.start(db, current_user, form, _now()))

    return await _run(db, work)


@router.post("/attempts/{attempt_id}/submit", response_model=dict)
async def submit_paper(
    attempt_id: UUID,
    body: PaperSubmission,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    now = _now()

    async def work():
        attempt = await study.submit(db, current_user, attempt_id, body.answers, now)
        return study.result_payload(attempt, reveal=attempt.form == "post")

    payload = await _run(db, work)
    return {**payload, "status_after": await study.status(db, current_user, now)}


@router.get("/attempts/{attempt_id}/result", response_model=dict)
async def get_result(
    attempt_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    async def work():
        attempt = await study.own_attempt(db, current_user, attempt_id)
        if attempt.status == "in_progress":
            raise study.StudyRefusal(409, "in_progress", "This sitting is still open")
        post = (await study.get_attempts(db, current_user.id)).get("post")
        return study.result_payload(attempt, reveal=post is not None and post.status in {"submitted", "expired"})

    return await _run(db, work)


@router.get("/practice/next", response_model=dict)
async def next_practice(db: AsyncSession = Depends(get_db, scope="function"), current_user: User = Depends(get_current_user)):
    return await _run(db, lambda: study.next_practice(db, current_user, _now()))


@router.post("/practice/answer", response_model=dict)
async def answer_practice(
    body: PracticeAnswer,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    return await _run(
        db,
        lambda: study.answer_practice(
            db, current_user, body.item_id, body.answer, _now(), record_exercise_results_for_user
        ),
    )


admin_router = APIRouter(prefix="/admin/learning-eval", tags=["Analytics"])


@admin_router.get("/report", response_model=dict)
async def study_report(
    include_rows: bool = False,
    # Monitoring default; the pre-registered final analysis is the script at 5000.
    draws: int = Query(2000, ge=100, le=10000),
    admin: User = Depends(require_resource("analytics")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The pre-registered analysis on live data, pseudonymous; ``include_rows`` adds the per-concept export."""
    learners, flow = await load_study(
        db,
        campaign_start=settings.LEARNING_EVAL_ENROLLMENT_OPENS_AT,
        campaign_end=settings.LEARNING_EVAL_ENROLLMENT_CLOSES_AT,
    )
    # Thousands of re-drawn assignments: CPU work that must not stall the event loop.
    report = await asyncio.to_thread(analyse, learners, flow, n_boot=2000, n_draws=draws)
    out: dict[str, Any] = {
        **report.to_dict(), "markdown": format_study_markdown(report),
        "campaign": campaign_payload(_now()),
        "analysis_status": "outcomes_available" if learners else "insufficient_outcomes",
    }
    if include_rows:
        out["rows"] = export_rows(learners)
    return out
