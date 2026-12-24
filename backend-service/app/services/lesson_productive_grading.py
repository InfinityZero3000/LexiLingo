"""Grade written and read-aloud lesson answers with the ai-service rubric.

The grade is stored on the QuestionAttempt and never read by scoring: it exists
so it can be compared with human labels before anything depends on it. An
abstention is stored too, because the abstain rate is part of what is measured.
In `feedback` mode the learner also sees `feedback_view` of it: quotes and bands,
never a score, a pass flag or a reference answer. That view is formative, not evidence.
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

MODES = frozenset({"off", "shadow", "feedback"})
_warned_modes: set[str] = set()


def grading_mode() -> str:
    """The configured mode; a value this code does not know is `off`, logged once."""
    mode = str(settings.LESSON_PRODUCTIVE_GRADING_MODE or "off").strip().lower()
    if mode in MODES:
        return mode
    if mode not in _warned_modes:
        _warned_modes.add(mode)
        logger.warning("Unknown LESSON_PRODUCTIVE_GRADING_MODE %r, treating it as off", mode)
    return "off"


def grading_enabled() -> bool:
    return grading_mode() in {"shadow", "feedback"}


def feedback_visible() -> bool:
    return grading_mode() == "feedback"


FEEDBACK_PENDING_SECONDS = 120
WRITING_CRITERIA = ("task_fulfilment", "coherence", "grammar", "vocabulary")
OWN_WORDS_REASONS = frozenset({"near_empty", "prompt_copy", "stuffing", "not_english"})
# The grader's pass line is 70 (WER 0.30). Read-aloud is "strong" from 85, a margin that
# absorbs tiny.en recognition noise on a good reader; below the pass line it is "focus".
READ_ALOUD_STRONG_SCORE = 85.0
READ_ALOUD_PARTLY_SCORE = 70.0


def _writing_band(score: Any) -> str:
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return "focus"
    return "strong" if score >= 3 else "partly" if score >= 2 else "focus"


def _read_aloud_band(score: Any) -> str:
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return "focus"
    return "strong" if score >= READ_ALOUD_STRONG_SCORE else "partly" if score >= READ_ALOUD_PARTLY_SCORE else "focus"


def feedback_view(grade: dict[str, Any] | None, answered_at: datetime, now: datetime, kind: str) -> dict[str, Any]:
    """What a learner may read about one answer. Never a score, pass flag, subscore, model or reference answer."""
    if grade is None:
        age = (now - answered_at).total_seconds()
        return {"kind": kind, "status": "pending" if age < FEEDBACK_PENDING_SECONDS else "unavailable"}
    if grade.get("abstain"):
        own = kind == "writing" and grade.get("abstain_reason") in OWN_WORDS_REASONS
        return {"kind": kind, "status": "own_words" if own else "unavailable"}
    if kind == "read_aloud":
        heard = grade.get("heard")
        if not isinstance(heard, str) or not heard.strip():
            return {"kind": kind, "status": "unavailable"}
        return {"kind": kind, "status": "ready", "heard": heard, "band": _read_aloud_band(grade.get("score"))}
    evidence = grade.get("evidence")
    subscores = grade.get("subscores")
    if not isinstance(evidence, dict) or not isinstance(subscores, dict):
        return {"kind": kind, "status": "unavailable"}
    criteria = [
        {"criterion": name, "band": _writing_band(subscores.get(name)), "quote": evidence[name]}
        for name in WRITING_CRITERIA
        if isinstance(evidence.get(name), str) and evidence[name].strip()
    ]
    if not criteria:
        return {"kind": kind, "status": "unavailable"}
    return {"kind": kind, "status": "ready", "criteria": criteria}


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
    counted = True
    try:
        async with AsyncSessionLocal() as db:
            if user_id is not None and await _is_test_account(db, user_id):
                if not feedback_visible():
                    return
                # Feedback mode grades test accounts so the owner can check it on prod; the rollup stays real-learner only.
                counted = False
            if cefr not in VALID_CEFR:
                if counted:
                    await record_skip(db, skill=skill, cefr="??", outcome=OUTCOME_SKIPPED_LEVEL)
                    await db.commit()
                return
            if await daily_cap_reached(db):
                if counted:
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
            if counted:
                await record_grade(db, skill=skill, cefr=cefr, grade=graded, latency_ms=latency_ms)
            await db.commit()
    except Exception:
        logger.warning("Storing productive grade failed", exc_info=True)
