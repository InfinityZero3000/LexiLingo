"""Shadow-grade written lesson answers with the ai-service rubric.

The grade is stored on the QuestionAttempt and never read by scoring: it exists
so it can be compared with human labels before anything depends on it. An
abstention is stored too, because the abstain rate is part of what is measured.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.clients.ai_service_client import grade_lesson_submission
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.real_users import real_user_clause
from app.models.progress import QuestionAttempt
from app.models.rbac import Role
from app.models.user import User
from app.services.productive_grade_stats import (
    OUTCOME_SKIPPED_LEVEL,
    VALID_CEFR,
    daily_cap_reached,
    record_grade,
    record_skip,
)

logger = logging.getLogger(__name__)

SHADOW_MODES = frozenset({"shadow"})


def grading_enabled() -> bool:
    return settings.LESSON_PRODUCTIVE_GRADING_MODE in SHADOW_MODES


def build_grading_request(
    *,
    exercise: dict[str, Any],
    question_id: str,
    cefr: str,
    answer_text: str | None = None,
    audio: bytes | None = None,
    skill: str = "writing",
) -> dict[str, Any]:
    variants = [str(exercise.get("correct_answer") or "").strip()]
    variants += [str(v).strip() for v in (exercise.get("accepted_answers") or [])]
    request: dict[str, Any] = {
        "skill": skill,
        "item_id": question_id,
        "item_revision": str(exercise.get("revision") or "1"),
        "cefr": cefr,
        "prompt": str(exercise.get("question") or ""),
        "reference_variants": [v for v in variants if v],
        "answer_text": answer_text,
    }
    if audio is not None:
        request["audio"] = audio
    return request


async def _is_test_account(db: Any, user_id: UUID) -> bool:
    """Seed and `test`-role accounts are not learners: grading them would only spend quota and skew rates."""
    real = await db.scalar(
        select(User.id)
        .join(Role, User.role_id == Role.id, isouter=True)
        .where(User.id == user_id, real_user_clause(), Role.slug.is_distinct_from("test"))
    )
    return real is None


async def grade_in_background(
    question_attempt_id: UUID, request: dict[str, Any], user_id: UUID | None = None
) -> None:
    """Own session: the request that scheduled this has already returned."""
    skill = str(request.get("skill") or "writing")
    cefr = str(request.get("cefr") or "").upper()
    try:
        async with AsyncSessionLocal() as db:
            if user_id is not None and await _is_test_account(db, user_id):
                return
            if cefr not in VALID_CEFR:
                await record_skip(db, skill=skill, cefr="??", outcome=OUTCOME_SKIPPED_LEVEL)
                await db.commit()
                return
            if await daily_cap_reached(db):
                await record_skip(db, skill=skill, cefr=cefr)
                await db.commit()
                return
    except Exception:
        logger.warning("Shadow grading cap check failed", exc_info=True)
        return
    started = time.monotonic()
    graded = await grade_lesson_submission(**request)
    latency_ms = int((time.monotonic() - started) * 1000)
    if graded is None:
        graded = {"abstain": True, "abstain_reason": "grader_unreachable", "score": 0}
    graded = {**graded, "skill": skill}
    try:
        async with AsyncSessionLocal() as db:
            row = await db.get(QuestionAttempt, question_attempt_id)
            if row is None or row.productive_grade is not None:
                return
            row.productive_grade = graded
            row.productive_graded_at = datetime.now(UTC)
            await record_grade(db, skill=skill, cefr=cefr, grade=graded, latency_ms=latency_ms)
            await db.commit()
    except Exception:
        logger.warning("Storing productive grade failed", exc_info=True)
