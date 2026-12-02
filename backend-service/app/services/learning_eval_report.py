"""Load the study's real data for analysis: pseudonymous, test accounts excluded."""

from __future__ import annotations

import hashlib
import hmac
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.learner_state import LearnerConceptState
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.rbac import Role
from app.models.user import User
from app.services.learning_eval_analysis import StudyLearner
from app.services.learning_eval_service import phase_of
from app.services.learning_eval_study import (
    EVAL_CONCEPT_PREFIX,
    PRACTICE,
    concept_scores,
    question_from_snapshot,
)

PRE_ITEMS_PER_CONCEPT = 2


def pseudonym(user_id: Any) -> str:
    """Stable per deployment, not reversible without the server's secret."""
    digest = hmac.new(settings.SECRET_KEY.encode(), str(user_id).encode(), hashlib.sha256)
    return digest.hexdigest()[:12]


async def load_study(
    db: AsyncSession, now: datetime | None = None
) -> tuple[list[StudyLearner], dict[str, int]]:
    now = now or datetime.now(UTC)
    test_ids = set(
        (
            await db.execute(select(User.id).join(Role, User.role_id == Role.id).where(Role.slug == "test"))
        ).scalars()
    )
    enrollments = list((await db.execute(select(LearningEvalEnrollment))).scalars())
    attempts: dict[tuple[Any, str], LearningEvalAttempt] = {
        (a.user_id, a.form): a for a in (await db.execute(select(LearningEvalAttempt))).scalars()
    }
    practice_states: dict[Any, list[LearnerConceptState]] = {}
    for state in (
        await db.execute(
            select(LearnerConceptState).where(
                LearnerConceptState.concept_id.startswith(EVAL_CONCEPT_PREFIX, autoescape=True)
            )
        )
    ).scalars():
        practice_states.setdefault(state.user_id, []).append(state)

    flow: Counter[str] = Counter()
    learners: list[StudyLearner] = []
    for enrollment in enrollments:
        if enrollment.user_id in test_ids:
            flow["excluded_test_accounts"] += 1
            continue
        flow["consented"] += 1
        own = {form: a for (uid, form), a in attempts.items() if uid == enrollment.user_id}
        # A Pre sitting abandoned past its deadline is void even if no request ever marked it.
        if enrollment.withdrawn_at is None and phase_of(enrollment, own, now) == "void":
            flow["void_pre_lapsed"] += 1
        if enrollment.withdrawn_at is not None:
            flow[f"withdrawn_{enrollment.withdrawal_scope or 'stop'}"] += 1
            if enrollment.withdrawal_scope == "delete":
                continue
        if enrollment.assigned_at is None or not enrollment.assignment_inputs:
            continue
        flow["randomised"] += 1
        post = attempts.get((enrollment.user_id, "post"))
        if post is None or post.status != "submitted" or not post.item_scores:
            flow["no_post_outcome"] += 1
            continue
        flow["analysed"] += 1

        inputs = enrollment.assignment_inputs
        post_scores = concept_scores(
            [question_from_snapshot(s) for s in post.items_snapshot], post.item_scores
        )
        arms = enrollment.assignment or {}
        practice_ids = {f"{EVAL_CONCEPT_PREFIX}{c}" for c, arm in arms.items() if arm == PRACTICE}
        dose = sum(
            max(0, s.attempt_count - PRE_ITEMS_PER_CONCEPT)
            for s in practice_states.get(enrollment.user_id, [])
            if s.concept_id in practice_ids
        )
        learners.append(
            StudyLearner(
                learner=pseudonym(enrollment.user_id),
                assignment=arms,
                skill={c: v["skill"] for c, v in inputs.items()},
                pre={c: float(v["pre_score"]) for c, v in inputs.items()},
                post=post_scores,
                late=bool(post.late),
                days_since_pre=post.days_since_pre,
                practice_answers=dose,
            )
        )
    return learners, dict(flow)


def export_rows(learners: list[StudyLearner]) -> list[dict[str, Any]]:
    """One row per (learner, concept): what an external analysis (R, Python) needs, nothing identifying."""
    return [
        {
            "learner": lr.learner,
            "concept": concept,
            "skill": lr.skill.get(concept),
            "arm": arm,
            "pre": lr.pre.get(concept),
            "post": lr.post.get(concept),
            "late": lr.late,
            "days_since_pre": lr.days_since_pre,
            "learner_practice_answers": lr.practice_answers,
        }
        for lr in learners
        for concept, arm in sorted(lr.assignment.items())
    ]
