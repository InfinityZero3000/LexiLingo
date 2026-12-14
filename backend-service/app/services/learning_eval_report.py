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
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.proficiency import ExerciseAttempt
from app.models.rbac import Role
from app.models.user import User
from app.services.learning_eval_analysis import StudyLearner
from app.services.learning_eval_campaign import is_real_account
from app.services.learning_eval_service import phase_of
from app.services.learning_eval_study import (
    concept_scores,
    post_window,
    question_from_snapshot,
)


def pseudonym(user_id: Any) -> str:
    """Stable per deployment, not reversible without the server's secret."""
    digest = hmac.new(settings.SECRET_KEY.encode(), str(user_id).encode(), hashlib.sha256)
    return digest.hexdigest()[:12]


async def load_study(
    db: AsyncSession, now: datetime | None = None, *,
    campaign_start: datetime | None = None, campaign_end: datetime | None = None,
) -> tuple[list[StudyLearner], dict[str, int]]:
    now = now or datetime.now(UTC)
    if (campaign_start is None) != (campaign_end is None):
        raise ValueError("Both campaign boundaries are required")
    if campaign_start is not None and campaign_end <= campaign_start:
        raise ValueError("Campaign end must follow campaign start")
    users = {u.id: u for u in (await db.execute(select(User))).scalars()}
    test_ids = set(
        (
            await db.execute(select(User.id).join(Role, User.role_id == Role.id).where(Role.slug == "test"))
        ).scalars()
    )
    enrollments = list((await db.execute(select(LearningEvalEnrollment).where(
        LearningEvalEnrollment.consented_at <= now
    ))).scalars())
    attempts: dict[tuple[Any, str], LearningEvalAttempt] = {
        (a.user_id, a.form): a for a in (await db.execute(select(LearningEvalAttempt).where(
            LearningEvalAttempt.started_at <= now,
            (LearningEvalAttempt.submitted_at.is_(None)) | (LearningEvalAttempt.submitted_at <= now),
        ))).scalars()
    }
    # Live concept counters include later observations; immutable attempt times
    # let the final extraction use exactly the declared cutoff.
    practice_dose: Counter[Any] = Counter((await db.execute(
        select(ExerciseAttempt.user_id).where(
            ExerciseAttempt.exercise_type == "learning_eval_practice",
            ExerciseAttempt.attempted_at <= now,
        )
    )).scalars())

    flow: Counter[str] = Counter()
    learners: list[StudyLearner] = []
    for enrollment in enrollments:
        consented = enrollment.consented_at
        consented = consented if consented.tzinfo else consented.replace(tzinfo=UTC)
        if campaign_start is not None and not campaign_start <= consented < campaign_end:
            continue
        user = users.get(enrollment.user_id)
        if enrollment.user_id in test_ids or user is None or not is_real_account(user):
            flow["excluded_test_accounts"] += 1
            continue
        flow["consented"] += 1
        own = {form: a for (uid, form), a in attempts.items() if uid == enrollment.user_id}
        phase = phase_of(enrollment, own, now)
        flow[f"phase_{phase}"] += 1
        # A Pre sitting abandoned past its deadline is void even if no request ever marked it.
        if enrollment.withdrawn_at is None and phase_of(enrollment, own, now) == "void":
            flow["void_pre_lapsed"] += 1
        if enrollment.withdrawn_at is not None:
            flow[f"withdrawn_{enrollment.withdrawal_scope or 'stop'}"] += 1
            if enrollment.withdrawal_scope == "delete":
                continue
        assigned = enrollment.assigned_at
        if assigned is None or not enrollment.assignment_inputs or (
            assigned if assigned.tzinfo else assigned.replace(tzinfo=UTC)
        ) > now:
            continue
        flow["randomised"] += 1
        pre = own.get("pre")
        if pre is not None and pre.submitted_at is not None:
            submitted = pre.submitted_at
            submitted = submitted if submitted.tzinfo else submitted.replace(tzinfo=UTC)
            opens, closes = post_window(submitted)
            if now < opens:
                flow["post_not_yet_due"] += 1
            elif now < closes:
                flow["post_window_open"] += 1
            else:
                flow["post_window_closed"] += 1
        post = attempts.get((enrollment.user_id, "post"))
        if post is None or post.status != "submitted" or not post.item_scores:
            flow["no_post_outcome"] += 1
            continue
        flow["analysed"] += 1
        flow["post_late" if post.late else "post_on_time"] += 1

        inputs = enrollment.assignment_inputs
        post_scores = concept_scores(
            [question_from_snapshot(s) for s in post.items_snapshot], post.item_scores
        )
        arms = enrollment.assignment or {}
        dose = practice_dose[enrollment.user_id]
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
