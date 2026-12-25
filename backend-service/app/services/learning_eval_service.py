"""Database side of the learning-effectiveness study; the rules live in learning_eval_study."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content import QuestionItem, TestExam
from app.models.learner_error import LearnerError
from app.models.learner_state import LearnerConceptState, LearnerObservationEvent
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.proficiency import ExerciseAttempt
from app.models.user import User
from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType
from app.services.learner_state import record_concept_observation
from app.services.learning_effectiveness_eval import (
    ISOMORPHIC_CONCEPT_PAIRS,
    POST_TEST_TITLE,
    PRE_TEST_TITLE,
)
from app.services.learning_eval_campaign import campaign_payload, enrollment_open, is_real_account
from app.services.learning_eval_practice_bank import PRACTICE_ITEMS, PracticeItem, grade_practice
from app.services.learning_eval_study import (
    ASSIGNMENT_PROCEDURE,
    CONSENT_VERSION,
    EVAL_CONCEPT_PREFIX,
    ITEM_BANK_VERSION,
    PRACTICE,
    SECONDS_PER_ITEM,
    assignment_inputs,
    concept_scores,
    display_answer,
    eval_concept_id,
    form_hash,
    grade_item,
    item_snapshot,
    new_assignment_seed,
    post_window,
    public_item,
    question_from_snapshot,
    stratified_assignment,
    study_phase,
)

logger = logging.getLogger(__name__)

SUBMIT_GRACE = timedelta(seconds=60)
# Bounds the practice dose: FSRS shortens the interval after every miss, and an
# unbounded loop on one concept would make "dose" mean "how often they failed".
MAX_PRACTICE_PER_CONCEPT = 6
PRACTICE_EXERCISE_TYPE = "learning_eval_practice"
PAPER_TITLES = {"pre": PRE_TEST_TITLE, "post": POST_TEST_TITLE}
_PAIRS = {p.concept_id: p for p in ISOMORPHIC_CONCEPT_PAIRS}


class StudyRefusal(Exception):
    """A request the study cannot serve; the route turns it into an HTTP refusal."""

    def __init__(
        self, status_code: int, reason: str, message: str, *, keep_writes: bool = False, **details: Any
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason
        # True only when the refusal *is* the state change worth keeping (a lapsed
        # sitting marked expired); any other refusal must leave nothing half-written.
        self.keep_writes = keep_writes
        self.details = {"reason": reason, **details}


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def get_enrollment(db: AsyncSession, user_id: Any) -> LearningEvalEnrollment | None:
    return (
        await db.execute(select(LearningEvalEnrollment).where(LearningEvalEnrollment.user_id == user_id))
    ).scalar_one_or_none()


async def lock_enrollment(db: AsyncSession, user_id: Any) -> LearningEvalEnrollment | None:
    """Serialise one learner's writes (submit, practice): the row lock makes a double tap wait,
    then see what the first request committed, instead of both passing the same checks."""
    return (
        await db.execute(
            select(LearningEvalEnrollment)
            .where(LearningEvalEnrollment.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def papers_ready(db: AsyncSession) -> bool:
    exams = (
        await db.execute(select(TestExam.question_ids).where(TestExam.title.in_(list(PAPER_TITLES.values()))))
    ).scalars().all()
    return len(exams) == len(PAPER_TITLES) and all(exams)


async def get_attempts(db: AsyncSession, user_id: Any) -> dict[str, LearningEvalAttempt]:
    rows = (await db.execute(select(LearningEvalAttempt).where(LearningEvalAttempt.user_id == user_id))).scalars()
    return {row.form: row for row in rows}


def phase_of(
    enrollment: LearningEvalEnrollment | None,
    attempts: dict[str, LearningEvalAttempt],
    now: datetime,
) -> str:
    pre, post = attempts.get("pre"), attempts.get("post")
    return study_phase(
        enrolled=enrollment is not None,
        withdrawn=enrollment is not None and enrollment.withdrawn_at is not None,
        void=enrollment is not None and enrollment.status == "void",
        pre_status=pre.status if pre else None,
        pre_submitted_at=_utc(pre.submitted_at) if pre else None,
        pre_expires_at=_utc(pre.expires_at) if pre else None,
        post_status=post.status if post else None,
        post_expires_at=_utc(post.expires_at) if post else None,
        now=now,
    )


async def status(db: AsyncSession, user: User, now: datetime) -> dict[str, Any]:
    enrollment = await get_enrollment(db, user.id)
    attempts = await get_attempts(db, user.id)
    phase = phase_of(enrollment, attempts, now)
    eligible = is_real_account(user)
    accepting = enrollment_open(now)
    if enrollment is None and (not eligible or not accepting):
        phase = "unavailable"
    pre, post = attempts.get("pre"), attempts.get("post")
    out: dict[str, Any] = {
        "phase": phase,
        "eligible": eligible,
        "campaign": campaign_payload(now),
        "consent_version": CONSENT_VERSION,
        "enrolled": enrollment is not None,
        "pre": _attempt_summary(pre),
        "post": _attempt_summary(post),
        "post_opens_at": None,
        "post_closes_at": None,
        "practice_ends_at": None,
        "practice": None,
        # False until seed_learning_eval_exams has run: the client hides the invitation.
        "papers_ready": await papers_ready(db),
    }
    if pre is not None and pre.status == "submitted" and pre.submitted_at is not None:
        opens, closes = post_window(_utc(pre.submitted_at))
        out["post_opens_at"] = opens.isoformat()
        out["post_closes_at"] = closes.isoformat()
        out["practice_ends_at"] = (opens - timedelta(hours=24)).isoformat()
        if phase == "practice" and enrollment is not None:
            out["practice"] = await _practice_progress(db, user, enrollment, now)
    return out


def _attempt_summary(attempt: LearningEvalAttempt | None) -> dict[str, Any] | None:
    if attempt is None:
        return None
    return {
        "attempt_id": str(attempt.id),
        "status": attempt.status,
        "score_pct": attempt.score_pct,
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "late": attempt.late,
    }


# ── consent / withdrawal ────────────────────────────────────────────────────────


async def consent(db: AsyncSession, user: User, version: str, now: datetime) -> LearningEvalEnrollment:
    if not is_real_account(user):
        raise StudyRefusal(403, "ineligible", "Only active real learner accounts may join the study")
    if version != CONSENT_VERSION:
        raise StudyRefusal(409, "stale_consent", "Consent text has changed", current_version=CONSENT_VERSION)
    user_id = user.id  # read before any rollback can expire the instance
    existing = await get_enrollment(db, user_id)
    if existing is not None:
        if existing.withdrawn_at is not None:
            # They have seen at least the consent and possibly the paper; a second
            # enrolment would not be a fresh, independent participant.
            raise StudyRefusal(409, "withdrawn", "Withdrawn participants cannot re-enrol")
        return existing
    if not enrollment_open(now):
        raise StudyRefusal(409, "recruitment_closed", "Study recruitment is not open")
    if not await papers_ready(db):
        # Enrolling someone who then cannot start would be a dead end.
        raise StudyRefusal(409, "no_paper", "The study papers have not been seeded")
    enrollment = LearningEvalEnrollment(
        user_id=user_id,
        consent_version=version,
        consented_at=now,
        item_bank_version=ITEM_BANK_VERSION,
        status="consented",
    )
    try:
        # A savepoint, so losing the race undoes only this insert and expires nothing else.
        async with db.begin_nested():
            db.add(enrollment)
    except IntegrityError:
        existing = await get_enrollment(db, user_id)
        if existing is None:
            raise
        return existing
    return enrollment


async def withdraw(db: AsyncSession, user: User, scope: str, now: datetime) -> None:
    if scope not in {"stop", "delete"}:
        raise StudyRefusal(422, "bad_scope", "scope must be 'stop' or 'delete'")
    enrollment = await get_enrollment(db, user.id)
    if enrollment is None:
        raise StudyRefusal(404, "not_enrolled", "Not enrolled")
    if enrollment.withdrawn_at is None:
        enrollment.withdrawn_phase = phase_of(enrollment, await get_attempts(db, user.id), now)
        enrollment.withdrawn_at = now
        enrollment.status = "withdrawn"
    enrollment.withdrawal_scope = scope
    if scope == "delete":
        await _purge_study_data(db, user.id)


async def _purge_study_data(db: AsyncSession, user_id: Any) -> None:
    """Everything the study wrote about this learner, except the enrolment row that records the withdrawal.

    Skill-score movement from practice answers is not reversible (it is an EMA
    folded into the score); that is stated on the consent screen.
    """
    await db.execute(delete(LearningEvalAttempt).where(LearningEvalAttempt.user_id == user_id))
    for model in (LearnerConceptState, LearnerObservationEvent):
        await db.execute(
            delete(model).where(
                model.user_id == user_id,
                model.concept_id.startswith(EVAL_CONCEPT_PREFIX, autoescape=True),
            )
        )
    await db.execute(
        delete(ExerciseAttempt).where(
            ExerciseAttempt.user_id == user_id,
            ExerciseAttempt.exercise_type == PRACTICE_EXERCISE_TYPE,
        )
    )
    errors = (await db.execute(select(LearnerError).where(LearnerError.user_id == user_id))).scalars()
    for error in errors:
        concept = (error.context or {}).get("concept_id") if isinstance(error.context, dict) else None
        if isinstance(concept, str) and concept.startswith(EVAL_CONCEPT_PREFIX):
            await db.delete(error)
    enrollment = await get_enrollment(db, user_id)
    if enrollment is not None:
        enrollment.assignment = None
        enrollment.assignment_inputs = None


# ── papers ──────────────────────────────────────────────────────────────────────


async def _paper_questions(db: AsyncSession, form: str) -> list[QuestionItem]:
    exam = (
        await db.execute(select(TestExam).where(TestExam.title == PAPER_TITLES[form]))
    ).scalar_one_or_none()
    ids = [str(i) for i in (exam.question_ids or [])] if exam is not None else []
    if not ids:
        raise StudyRefusal(409, "no_paper", f"The {form}-test paper has not been seeded")
    by_id = {
        str(q.id): q
        for q in (await db.execute(select(QuestionItem).where(QuestionItem.id.in_(ids)))).scalars()
    }
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise StudyRefusal(409, "paper_incomplete", f"{len(missing)} {form}-test items are missing")
    return [by_id[i] for i in ids]


def paper_payload(attempt: LearningEvalAttempt) -> dict[str, Any]:
    return {
        "attempt_id": str(attempt.id),
        "form": attempt.form,
        "status": attempt.status,
        "started_at": attempt.started_at.isoformat(),
        "expires_at": attempt.expires_at.isoformat(),
        "answers": attempt.answers or {},
        "questions": [public_item(question_from_snapshot(s)) for s in attempt.items_snapshot],
    }


def _lapsed(attempt: LearningEvalAttempt, now: datetime) -> bool:
    return attempt.status == "in_progress" and now > _utc(attempt.expires_at) + SUBMIT_GRACE


async def _expire(db: AsyncSession, attempt: LearningEvalAttempt, enrollment: LearningEvalEnrollment) -> None:
    attempt.status = "expired"
    if attempt.form == "pre":
        enrollment.status = "void"


async def start(db: AsyncSession, user: User, form: str, now: datetime) -> LearningEvalAttempt:
    if form not in PAPER_TITLES:
        raise StudyRefusal(404, "bad_form", "Unknown paper")
    user_id = user.id
    if not is_real_account(user):
        raise StudyRefusal(403, "ineligible", "This account is not eligible for the study")
    # Locked like submit: two starts at once must not both create a sitting.
    enrollment = await lock_enrollment(db, user_id)
    attempts = await get_attempts(db, user_id)
    existing = attempts.get(form)
    if existing is not None and existing.status == "in_progress":
        if _lapsed(existing, now) and enrollment is not None:
            await _expire(db, existing, enrollment)
            raise StudyRefusal(410, "expired", "This sitting has lapsed", keep_writes=True)
        return existing
    if form == "pre" and not enrollment_open(now):
        raise StudyRefusal(409, "recruitment_closed", "The Pre-test must start during recruitment")
    phase = phase_of(enrollment, attempts, now)
    if phase != form:
        details: dict[str, Any] = {"phase": phase}
        if phase in {"practice", "wait"} and attempts.get("pre") and attempts["pre"].submitted_at:
            details["post_opens_at"] = post_window(_utc(attempts["pre"].submitted_at))[0].isoformat()
        raise StudyRefusal(403, "not_available", f"The {form}-test is not available now", **details)

    questions = await _paper_questions(db, form)
    snapshots = [item_snapshot(q) for q in questions]
    ids = [s["id"] for s in snapshots]
    attempt = LearningEvalAttempt(
        user_id=user_id,
        form=form,
        question_ids=ids,
        form_hash=form_hash(ids),
        items_snapshot=snapshots,
        answers={},
        status="in_progress",
        started_at=now,
        expires_at=now + timedelta(seconds=SECONDS_PER_ITEM * len(ids)),
    )
    try:
        async with db.begin_nested():
            db.add(attempt)
    except IntegrityError:
        # A double tap raced us to the unique (user_id, form) row: resume it.
        raced = (await get_attempts(db, user_id)).get(form)
        if raced is None:
            raise
        return raced
    return attempt


async def own_attempt(db: AsyncSession, user: User, attempt_id: Any) -> LearningEvalAttempt:
    attempt = await db.get(LearningEvalAttempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise StudyRefusal(404, "not_found", "Attempt not found")
    return attempt


async def submit(
    db: AsyncSession, user: User, attempt_id: Any, answers: dict[str, Any], now: datetime
) -> LearningEvalAttempt:
    enrollment = await lock_enrollment(db, user.id)
    attempt = await own_attempt(db, user, attempt_id)
    await db.refresh(attempt)  # a concurrent submit may have closed it while we waited for the lock
    if enrollment is None or enrollment.withdrawn_at is not None:
        raise StudyRefusal(403, "not_enrolled", "Not taking part in the study")
    if attempt.status != "in_progress":
        raise StudyRefusal(409, "closed", "This sitting is already closed", status=attempt.status)
    if _lapsed(attempt, now):
        await _expire(db, attempt, enrollment)
        raise StudyRefusal(410, "expired", "This sitting has lapsed", keep_writes=True)

    snapshots = attempt.items_snapshot
    item_scores = {
        s["id"]: 1.0 if grade_item(question_from_snapshot(s), answers.get(s["id"])) else 0.0 for s in snapshots
    }
    attempt.answers = {s["id"]: answers.get(s["id"]) for s in snapshots}
    attempt.item_scores = item_scores
    attempt.score_pct = round(100.0 * sum(item_scores.values()) / max(1, len(item_scores)), 2)
    attempt.submitted_at = now
    attempt.status = "submitted"

    if attempt.form == "pre":
        await _assign_once(db, enrollment, snapshots, item_scores, now)
        await _seed_practice_states(db, user, enrollment, snapshots, item_scores, now)
    else:
        pre = (await get_attempts(db, user.id)).get("pre")
        pre_at = _utc(pre.submitted_at) if pre and pre.submitted_at else None
        if pre_at is not None:
            attempt.days_since_pre = round((now - pre_at).total_seconds() / 86_400.0, 3)
            attempt.late = now > post_window(pre_at)[1]
        enrollment.status = "post_done"
    return attempt


async def _assign_once(
    db: AsyncSession,
    enrollment: LearningEvalEnrollment,
    snapshots: list[dict[str, Any]],
    item_scores: dict[str, float],
    now: datetime,
) -> None:
    """Write the arm assignment exactly once: an UPDATE guarded on ``assigned_at IS NULL``.

    The guard is the timestamp, not the JSON column: PortableJSON stores a
    Python ``None`` as JSON ``null``, which ``IS NULL`` does not match.
    """
    questions = [question_from_snapshot(s) for s in snapshots]
    pre_scores = concept_scores(questions, item_scores)
    skills = {s["concept_id"]: s["skill"] for s in snapshots if s.get("concept_id")}
    seed = new_assignment_seed()
    arms = stratified_assignment(skills, pre_scores, seed)
    result = await db.execute(
        update(LearningEvalEnrollment)
        .where(LearningEvalEnrollment.id == enrollment.id, LearningEvalEnrollment.assigned_at.is_(None))
        .values(
            assignment=arms,
            assignment_seed=seed,
            assignment_procedure=ASSIGNMENT_PROCEDURE,
            assignment_inputs=assignment_inputs(skills, pre_scores),
            assigned_at=now,
            status="pre_done",
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise StudyRefusal(409, "already_assigned", "Concepts were already assigned")
    await db.refresh(enrollment)


async def _seed_practice_states(
    db: AsyncSession,
    user: User,
    enrollment: LearningEvalEnrollment,
    snapshots: list[dict[str, Any]],
    item_scores: dict[str, float],
    now: datetime,
) -> None:
    """Pre answers become the first evidence for practice-arm concepts only.

    Control concepts get no ``eval:`` state at all: a schedule for them would
    be the first step towards practising them.
    """
    arms = enrollment.assignment or {}
    # The observation event_id hashes source, user, concept and time, so two
    # items of one concept at the same instant would dedupe into one.
    for offset, s in enumerate(snapshots):
        concept = s.get("concept_id")
        if not concept or arms.get(concept) != PRACTICE:
            continue
        await record_concept_observation(
            db,
            user_id=user.id,
            concept_id=eval_concept_id(concept),
            outcome="correct" if item_scores.get(s["id"]) else "incorrect",
            confidence=1.0,
            source="learning_eval_pre",
            observed_at=now + timedelta(microseconds=offset),
            question_format="fill_blank" if s.get("type") == "typed" else "multiple_choice",
        )


def result_payload(attempt: LearningEvalAttempt, reveal: bool) -> dict[str, Any]:
    """Answers stay hidden until the Post-test is in: feedback would teach control concepts."""
    out: dict[str, Any] = {
        "attempt_id": str(attempt.id),
        "form": attempt.form,
        "status": attempt.status,
        "score_pct": attempt.score_pct,
        "late": attempt.late,
        "answers_revealed": reveal,
    }
    if reveal:
        out["items"] = [
            {
                **public_item(question_from_snapshot(s)),
                "given": (attempt.answers or {}).get(s["id"]),
                "correct": bool((attempt.item_scores or {}).get(s["id"])),
                "correct_answer": display_answer(s),
                "explanation": s.get("explanation"),
            }
            for s in attempt.items_snapshot
        ]
    return out


# ── practice ────────────────────────────────────────────────────────────────────


def _practice_concepts(enrollment: LearningEvalEnrollment) -> list[str]:
    return sorted(c for c, arm in (enrollment.assignment or {}).items() if arm == PRACTICE)


async def _practice_states(
    db: AsyncSession, user: User, enrollment: LearningEvalEnrollment
) -> dict[str, LearnerConceptState]:
    ids = [eval_concept_id(c) for c in _practice_concepts(enrollment)]
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(LearnerConceptState).where(
                LearnerConceptState.user_id == user.id, LearnerConceptState.concept_id.in_(ids)
            )
        )
    ).scalars()
    return {row.concept_id[len(EVAL_CONCEPT_PREFIX):]: row for row in rows}


def _practice_done(state: LearnerConceptState | None, pre_items: int = 2) -> int:
    return max(0, (state.attempt_count if state else 0) - pre_items)


async def _practice_progress(
    db: AsyncSession, user: User, enrollment: LearningEvalEnrollment, now: datetime
) -> dict[str, Any]:
    states = await _practice_states(db, user, enrollment)
    concepts = _practice_concepts(enrollment)
    done = sum(min(MAX_PRACTICE_PER_CONCEPT, _practice_done(states.get(c))) for c in concepts)
    due = [c for c in concepts if _is_due(states.get(c), now)]
    return {"answered": done, "cap": MAX_PRACTICE_PER_CONCEPT * len(concepts), "due_now": len(due)}


def _is_due(state: LearnerConceptState | None, now: datetime) -> bool:
    if state is None:
        return True  # never seen: the Pre seed failed or was skipped, so start it now
    if _practice_done(state) >= MAX_PRACTICE_PER_CONCEPT:
        return False
    return state.next_review_at is None or _utc(state.next_review_at) <= now


def _item_for(concept: str, state: LearnerConceptState | None) -> tuple[str, PracticeItem]:
    items = PRACTICE_ITEMS[concept]
    index = _practice_done(state) % len(items)
    return f"{concept}#{index}", items[index]


async def _require_practice(
    db: AsyncSession, user: User, now: datetime, *, lock: bool = False
) -> LearningEvalEnrollment:
    enrollment = await (lock_enrollment if lock else get_enrollment)(db, user.id)
    attempts = await get_attempts(db, user.id)
    phase = phase_of(enrollment, attempts, now)
    if phase != "practice" or enrollment is None:
        raise StudyRefusal(403, "not_practice_phase", "Practice is not open", phase=phase)
    return enrollment


async def next_practice(db: AsyncSession, user: User, now: datetime) -> dict[str, Any]:
    enrollment = await _require_practice(db, user, now)
    states = await _practice_states(db, user, enrollment)
    concepts = _practice_concepts(enrollment)
    due = sorted(
        (c for c in concepts if _is_due(states.get(c), now)),
        key=lambda c: (_utc(states[c].next_review_at) if states.get(c) and states[c].next_review_at else now, c),
    )
    if not due:
        upcoming = [
            _utc(states[c].next_review_at)
            for c in concepts
            if states.get(c) is not None
            and states[c].next_review_at is not None
            and _practice_done(states[c]) < MAX_PRACTICE_PER_CONCEPT
        ]
        return {"item": None, "next_due_at": min(upcoming).isoformat() if upcoming else None}
    concept = due[0]
    item_id, item = _item_for(concept, states.get(concept))
    return {
        "item": {
            "id": item_id,
            "type": "multiple_choice" if item.options else "typed",
            "prompt": item.prompt,
            "options": list(item.options),
        },
        "next_due_at": None,
    }


async def answer_practice(
    db: AsyncSession,
    user: User,
    item_id: str,
    answer: str | None,
    now: datetime,
    record_results: Any,
) -> dict[str, Any]:
    """Grade one practice answer and send it to both learner engines.

    ``record_results`` is ``record_exercise_results_for_user``, passed in so
    this module does not import a route module.
    """
    # Locked: two in-flight answers to one item would otherwise both pass the
    # stale/not-due checks and count as two pieces of evidence.
    enrollment = await _require_practice(db, user, now, lock=True)
    concept, _, index = item_id.partition("#")
    if concept not in _practice_concepts(enrollment):
        raise StudyRefusal(403, "not_practice_concept", "That concept is not in your practice set")
    states = await _practice_states(db, user, enrollment)
    state = states.get(concept)
    expected_id, item = _item_for(concept, state)
    if item_id != expected_id:
        raise StudyRefusal(409, "stale_item", "Fetch the next practice item first", expected=expected_id)
    if not _is_due(state, now):
        raise StudyRefusal(409, "not_due", "This concept is not due yet")

    correct = grade_practice(item, answer)
    pair = _PAIRS[concept]
    await record_results(
        db,
        user,
        [
            ExerciseResult(
                exercise_type=PRACTICE_EXERCISE_TYPE,
                skill=SkillType(pair.skill),
                difficulty_level=ProficiencyLevel(pair.cefr_level),
                is_correct=correct,
                score=100.0 if correct else 0.0,
                submitted_answer=answer,
                correct_answer=item.accepted[0],
                concept_id=eval_concept_id(concept),
                question_format=item.question_format,
            )
        ],
    )
    refreshed = (await _practice_states(db, user, enrollment)).get(concept)
    return {
        "correct": correct,
        "correct_answer": item.accepted[0],
        "explanation": pair.explanation,
        "next_review_at": _utc(refreshed.next_review_at).isoformat() if refreshed and refreshed.next_review_at else None,
    }
