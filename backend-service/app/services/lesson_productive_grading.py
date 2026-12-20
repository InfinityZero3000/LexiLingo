"""Shadow-grade written lesson answers with the ai-service rubric.

The grade is stored on the QuestionAttempt and never read by scoring: it exists
so it can be compared with human labels before anything depends on it. An
abstention is stored too, because the abstain rate is part of what is measured.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.clients.ai_service_client import grade_lesson_submission
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.progress import QuestionAttempt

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


async def grade_in_background(question_attempt_id: UUID, request: dict[str, Any]) -> None:
    """Own session: the request that scheduled this has already returned."""
    graded = await grade_lesson_submission(**request)
    if graded is None:
        graded = {"abstain": True, "abstain_reason": "grader_unreachable", "score": 0}
    try:
        async with AsyncSessionLocal() as db:
            row = await db.get(QuestionAttempt, question_attempt_id)
            if row is None or row.productive_grade is not None:
                return
            row.productive_grade = graded
            row.productive_graded_at = datetime.now(timezone.utc)
            await db.commit()
    except Exception:
        logger.warning("Storing productive grade failed", exc_info=True)
