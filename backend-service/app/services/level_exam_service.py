"""The CEFR promotion exam: who may sit it, what the paper is, how it is graded.

The paper has one section per level above the learner's certified level, at most
`MAX_LEVELS_PER_PAPER` of them and as far as the question bank reaches. A section
passes at its exam's `passing_score`; the result is the highest level reached through an unbroken run of passed
sections, so one sitting can certify several levels at once. Failing the first
section changes nothing and starts a cooldown that grows with each failure in a row
(24 h, 72 h, then 7 days) until a sitting passes.

Only a passed section's key is shown afterwards, and no question a learner met in
the last 30 days is drawn again: a level without five fresh questions is left off
the paper, so a guesser cannot learn the bank by failing.

Questions come from `question_bank`; a row an AI drafted is drawn only once a
person approved it (`question_review.is_servable`). A published `test_exams` row for a level
narrows the pool to its curated `question_ids` when it holds enough of that
level, and supplies the pass mark. A question the server cannot grade with
certainty (not multiple choice, or its answer is not one of its options) is
left out of the paper rather than guessed.
"""

from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cefr import CEFR_LEVELS
from app.core.db_locks import lock_row, lock_users
from app.models.content import QuestionItem, TestExam
from app.models.proficiency import ExamItemExposure, LevelAssessmentTest, LevelExamAttempt
from app.models.user import User
from app.services.cefr_level_service import (
    LevelChange,
    apply_level_change,
    get_or_create_profile,
    level_index,
    level_verified,
    normalise_level,
)
from app.services.question_review import is_ai, is_servable, question_hash
from app.services.rank_service import rank_proficiency_level

logger = logging.getLogger(__name__)

# How a paper is built and graded, stored on every section so a later engine (CAT)
# can sit beside this one; a section without it is from before the field existed.
ENGINE = "fixed-sections-v1"

SECTION_SIZE = 5
# A level exists on the paper only with three sections' worth of questions, so a
# learner meets it fresh at least three times inside REUSE_WINDOW.
# 15 is also the smallest servable pool on prod (C1, 2026-12-24), so no level drops out.
MIN_SECTION_POOL = 15
MIN_GRADED_QUESTIONS = 3
SECONDS_PER_QUESTION = 90
SUBMIT_GRACE = timedelta(seconds=60)
# Indexed by failed-or-lapsed sittings in a row since the last pass, capped at the last.
# A flat 24 h let a guesser sit 30 times a month (~38% to pass a 4-of-5 section).
COOLDOWNS = (timedelta(hours=24), timedelta(hours=72), timedelta(days=7))
# Failures older than this do not count toward the run: a learner back after months starts at 24 h.
FAILURE_WINDOW = timedelta(days=60)
# A question shown to a learner is not drawn for them again within this window.
REUSE_WINDOW = timedelta(days=30)
# Owner decision (2026-12-25, until adaptive testing): one sitting reaches at most two
# levels up, so a strong learner does not drain the small C1/C2 pools in one go.
MAX_LEVELS_PER_PAPER = 2
EXCUSE_MIN_REASON = 20
DEFAULT_PASS_PERCENT = 70
_CHOICE_TYPES = {"mcq", "multiple_choice", "single_choice"}


def normalise_answer(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def _options(question: QuestionItem) -> list[str]:
    raw = question.options
    if not isinstance(raw, list):
        return []
    return [str(option) for option in raw if isinstance(option, (str, int, float))]


def correct_option(question: QuestionItem) -> str | None:
    """The option text that is correct, or None when it cannot be told for sure."""
    options = _options(question)
    answer = question.answer
    if isinstance(answer, dict):
        for key in ("correct", "answer", "value"):
            if key in answer:
                answer = answer[key]
                break
        else:
            return None
    if isinstance(answer, list) and len(answer) == 1:
        answer = answer[0]
    if isinstance(answer, int) and not isinstance(answer, bool):
        return options[answer] if 0 <= answer < len(options) else None
    if isinstance(answer, str):
        matches = [option for option in options if normalise_answer(option) == normalise_answer(answer)]
        return matches[0] if len(matches) == 1 else None
    return None


def is_gradable(question: QuestionItem) -> bool:
    return (
        (question.question_type or "mcq").lower() in _CHOICE_TYPES
        and len(_options(question)) >= 2
        and correct_option(question) is not None
    )


def answer_text(question: QuestionItem, given: Any) -> str | None:
    options = _options(question)
    if isinstance(given, int) and not isinstance(given, bool):
        return options[given] if 0 <= given < len(options) else None
    if isinstance(given, str):
        return given
    return None


def public_question(question: QuestionItem, level: str) -> dict[str, Any]:
    """What the learner sees while sitting the exam: no answer, no explanation."""
    return {
        "id": str(question.id),
        "level": level,
        "question_type": question.question_type or "mcq",
        "prompt": question.prompt,
        "options": _options(question),
    }


async def _section_pool(db: AsyncSession, level: str) -> tuple[list[QuestionItem], int]:
    exam = (
        await db.execute(
            select(TestExam)
            .where(TestExam.level == level, TestExam.is_published.is_(True))
            .order_by(desc(TestExam.updated_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    questions = [
        question
        for question in (
            await db.execute(
                select(QuestionItem).where(
                    QuestionItem.difficulty_level == level,
                    QuestionItem.is_active.is_(True),
                )
            )
        ).scalars()
        # Pre/Post-test items are a held-out instrument; seeing one here first
        # would inflate the post-test score it exists to measure.
        if is_gradable(question)
        and is_servable(question)
        and "learning_eval" not in (question.tags or [])
    ]
    if exam is not None and isinstance(exam.question_ids, list):
        curated = {str(question_id) for question_id in exam.question_ids}
        # An approved AI question was curated by its review, so it joins the curated list.
        preferred = [
            question for question in questions if str(question.id) in curated or is_ai(question)
        ]
        if len(preferred) >= MIN_SECTION_POOL:
            questions = preferred
    pass_percent = exam.passing_score if exam is not None and exam.passing_score else DEFAULT_PASS_PERCENT
    return questions, int(pass_percent)


def levels_above(level: str) -> list[str]:
    return list(CEFR_LEVELS[level_index(level) + 1 :])


async def seen_question_times(
    db: AsyncSession, user_id: Any, now: datetime | None = None
) -> dict[str, datetime]:
    """Question id -> when this learner last met it, over the last REUSE_WINDOW."""
    now = now or datetime.now(UTC)
    rows = await db.execute(
        select(LevelExamAttempt.sections, LevelExamAttempt.started_at).where(
            LevelExamAttempt.user_id == user_id,
            # Strict: at exactly REUSE_WINDOW the question is fresh, as `_reopens_at` promises.
            LevelExamAttempt.started_at > now - REUSE_WINDOW,
        )
    )
    seen: dict[str, datetime] = {}
    for sections, started_at in rows.all():
        started = as_utc(started_at)
        for section in sections or []:
            for question_id in (section or {}).get("question_ids", []):
                key = str(question_id)
                if key not in seen or seen[key] < started:
                    seen[key] = started
    return seen


async def seen_question_ids(
    db: AsyncSession, user_id: Any, now: datetime | None = None
) -> set[str]:
    """Every question this learner was shown in a sitting within REUSE_WINDOW."""
    return set(await seen_question_times(db, user_id, now))


async def build_paper(
    db: AsyncSession,
    from_level: str,
    rng: random.Random | None = None,
    seen: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Sections from the next level up, stopping at the first level the bank cannot
    fill with questions outside `seen`. A repeat is never drawn: a learner who met a
    question recently may have memorised it."""
    rng = rng or random.SystemRandom()
    seen = seen or set()
    sections: list[dict[str, Any]] = []
    for level in levels_above(from_level)[:MAX_LEVELS_PER_PAPER]:
        pool, pass_percent = await _section_pool(db, level)
        if len(pool) < MIN_SECTION_POOL:
            _warn_small_pool(level, len(pool))
            break
        fresh = [question for question in pool if str(question.id) not in seen]
        if len(fresh) < SECTION_SIZE:
            break
        picked = rng.sample(fresh, SECTION_SIZE)
        sections.append(
            {
                "level": level,
                "question_ids": [str(question.id) for question in picked],
                "pass_percent": pass_percent,
                "engine": ENGINE,
            }
        )
    return sections


def _warn_small_pool(level: str, size: int) -> None:
    logger.warning(
        "level exam: %s has %d servable questions, below MIN_SECTION_POOL=%d; it is left off papers",
        level, size, MIN_SECTION_POOL,
    )


async def load_questions(
    db: AsyncSession, sections: list[dict[str, Any]]
) -> dict[str, QuestionItem]:
    ids = [question_id for section in sections for question_id in section["question_ids"]]
    if not ids:
        return {}
    rows = (
        await db.execute(select(QuestionItem).where(QuestionItem.id.in_(ids)))
    ).scalars()
    return {str(row.id): row for row in rows}


def grade(
    sections: list[dict[str, Any]],
    questions: dict[str, QuestionItem],
    answers: dict[str, Any],
) -> tuple[str | None, list[dict[str, Any]], float]:
    """(result level or None, per-section scores, overall percent).

    A question deleted since the paper was drawn is not counted against the
    learner: a section is marked over the questions still there, and one left
    with fewer than MIN_GRADED_QUESTIONS is `graded: False` rather than failed.
    An ungraded section ends the run of passed sections, so nothing is
    certified on evidence we do not have.
    """
    scores: list[dict[str, Any]] = []
    result: str | None = None
    unbroken = True
    correct_total = 0
    question_total = 0
    for section in sections:
        correct = 0
        total = 0
        for question_id in section["question_ids"]:
            question = questions.get(question_id)
            if question is None:
                continue
            total += 1
            given = answer_text(question, answers.get(question_id))
            if given is not None and normalise_answer(given) == normalise_answer(correct_option(question)):
                correct += 1
        graded = total >= MIN_GRADED_QUESTIONS
        passed = graded and correct * 100 >= section["pass_percent"] * total
        scores.append(
            {
                "level": section["level"],
                "correct": correct,
                "total": total,
                "passed": passed,
                "graded": graded,
            }
        )
        if unbroken and passed:
            result = section["level"]
        else:
            unbroken = False
        if graded:
            correct_total += correct
            question_total += total
    percent = round(correct_total * 100 / question_total, 1) if question_total else 0.0
    return result, scores, percent


def revealed_levels(
    sections: list[dict[str, Any]], section_scores: list[dict[str, Any]] | None
) -> set[str]:
    """Levels whose answer key the learner may see: the passed sections only. The key
    of a failed section is the study guide for retaking that level, so neither it nor
    anything above it is shown. A sitting never graded (expired) shows nothing."""
    levels: set[str] = set()
    scores = {score["level"]: score for score in section_scores or []}
    for section in sections:
        if not (scores.get(section["level"]) or {}).get("passed"):
            break
        levels.add(section["level"])
    return levels


def mark_hidden(
    sections: list[dict[str, Any]], section_scores: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Per-section scores for the learner. A hidden section shows its level only: even a
    count of right answers would tell the learner something about a paper they will sit.
    The first hidden one is where the run stopped, so it also says it was not passed."""
    shown = revealed_levels(sections, section_scores)
    marked: list[dict[str, Any]] = []
    stopped = False
    for score in section_scores or []:
        if score["level"] in shown:
            marked.append({**score, "hidden": False})
        elif not stopped:
            stopped = True
            marked.append(
                {
                    "level": score["level"],
                    "hidden": True,
                    "passed": False,
                    "graded": score.get("graded", True),
                }
            )
        else:
            marked.append({"level": score["level"], "hidden": True})
    return marked


def visible_percent(
    sections: list[dict[str, Any]], section_scores: list[dict[str, Any]] | None
) -> float | None:
    """The overall score over the sections whose key is shown; None when none is."""
    shown = revealed_levels(sections, section_scores)
    visible = [score for score in section_scores or [] if score["level"] in shown]
    correct = sum(int(score.get("correct") or 0) for score in visible)
    total = sum(int(score.get("total") or 0) for score in visible)
    return round(correct * 100 / total, 1) if total else None


def is_void(section_scores: list[dict[str, Any]] | None) -> bool:
    """The run of passed sections ended before it began, on a section we could not grade.

    That says nothing about the learner, whatever the later sections scored:
    no level is certified and no cooldown starts. A run that ends on a graded,
    failed section is an ordinary failure.
    """
    return bool(section_scores) and not section_scores[0].get("graded", True)


async def latest_attempt(db: AsyncSession, user_id: Any) -> LevelExamAttempt | None:
    return (
        await db.execute(
            select(LevelExamAttempt)
            .where(LevelExamAttempt.user_id == user_id)
            .order_by(desc(LevelExamAttempt.started_at))
            .limit(1)
        )
    ).scalar_one_or_none()


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def is_past_deadline(attempt: LevelExamAttempt, now: datetime) -> bool:
    return now > as_utc(attempt.expires_at) + SUBMIT_GRACE


def is_failure(attempt: Any, now: datetime) -> bool:
    """Failed, expired, or open past its deadline (never submitted). A void or excused
    sitting is not. `attempt` is a row or anything with its columns."""
    if attempt.status == "expired":
        return True
    if attempt.status == "in_progress":
        return is_past_deadline(attempt, now)
    return (
        attempt.status == "submitted"
        and attempt.result_level is None
        and not is_void(attempt.section_scores)
    )


def cooldown_after(failures: int) -> timedelta:
    return COOLDOWNS[min(max(failures, 1), len(COOLDOWNS)) - 1]


async def consecutive_failures(
    db: AsyncSession, attempt: LevelExamAttempt, now: datetime
) -> int:
    """Failed or lapsed sittings in a row up to and including `attempt`, back to the last
    one that certified a level and within FAILURE_WINDOW, counted up to the cap.
    Void and excused sittings neither count nor break the run."""
    started = as_utc(attempt.started_at)
    rows = await db.execute(
        select(
            LevelExamAttempt.status,
            LevelExamAttempt.result_level,
            LevelExamAttempt.section_scores,
            LevelExamAttempt.expires_at,
        )
        .where(
            LevelExamAttempt.user_id == attempt.user_id,
            LevelExamAttempt.started_at <= started,
            LevelExamAttempt.started_at > started - FAILURE_WINDOW,
        )
        .order_by(desc(LevelExamAttempt.started_at))
        .limit(50)
    )
    failures = 0
    for row in rows.all():
        if row.status == "submitted" and row.result_level is not None:
            break
        if is_failure(row, now):
            failures += 1
            if failures >= len(COOLDOWNS):
                break
    return failures


async def retry_at(
    db: AsyncSession, attempt: LevelExamAttempt, now: datetime | None = None
) -> datetime | None:
    """When a failed or lapsed sitting allows the next one; None if it did not fail.

    What the learner was told when it closed is stored, so a later rule change does not move it."""
    now = now or datetime.now(UTC)
    if not is_failure(attempt, now):
        return None
    if attempt.retry_at is not None:
        return as_utc(attempt.retry_at)
    ended = attempt.submitted_at or attempt.expires_at
    return as_utc(ended) + cooldown_after(await consecutive_failures(db, attempt, now))


async def _fix_retry_at(db: AsyncSession, attempt: LevelExamAttempt, now: datetime) -> datetime | None:
    attempt.retry_at = None
    attempt.retry_at = await retry_at(db, attempt, now)
    return attempt.retry_at


async def _record_shown(db: AsyncSession, attempt: LevelExamAttempt) -> None:
    questions = await load_questions(db, attempt.sections)
    db.add_all(
        ExamItemExposure(
            attempt_id=attempt.id,
            question_id=question.id,
            user_id=attempt.user_id,
            content_hash=question_hash(question),
            shown_at=attempt.started_at,
        )
        for question in questions.values()
    )


async def _record_answers(
    db: AsyncSession, attempt: LevelExamAttempt, questions: dict[str, QuestionItem], answers: dict[str, Any]
) -> None:
    shown = await db.scalars(select(ExamItemExposure).where(ExamItemExposure.attempt_id == attempt.id))
    for row in shown:
        question = questions.get(str(row.question_id))
        given = answer_text(question, answers.get(str(row.question_id))) if question else None
        row.answered = given is not None
        # Edited since it was shown: the answer says nothing about the item as it is now.
        if question is not None and question_hash(question) == row.content_hash:
            row.correct = given is not None and normalise_answer(given) == normalise_answer(correct_option(question))


def _reopens_at(pool_ids: set[str], seen: dict[str, datetime]) -> datetime:
    """When enough seen questions of the pool leave REUSE_WINDOW to fill a section."""
    fresh = len(pool_ids - seen.keys())
    ages = sorted(seen[question_id] for question_id in pool_ids & seen.keys())
    return ages[SECTION_SIZE - fresh - 1] + REUSE_WINDOW


async def eligibility(
    db: AsyncSession,
    user: User,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Whether the learner may start a sitting now, and if not, why.

    Checked in this order: nothing above to reach, a sitting already open,
    the cooldown after a failure, a bank that can fill the first section, and
    enough of it the learner has not met within REUSE_WINDOW (`pool_exhausted`).
    There is no readiness gate: skill scores are not exam evidence.
    """
    now = now or datetime.now(UTC)
    certified = rank_proficiency_level(user)
    above = levels_above(certified)
    base: dict[str, Any] = {
        "available": False,
        "reason": None,
        "from_level": certified,
        "target_level": above[0] if above else None,
        "retry_at": None,
        "attempt_id": None,
    }
    if not above:
        return {**base, "reason": "max_level"}

    last = await latest_attempt(db, user.id)
    if last is not None and last.status == "in_progress" and not is_past_deadline(last, now):
        return {**base, "available": True, "reason": "in_progress", "attempt_id": str(last.id)}
    if last is not None:
        # A sitting lapsed without a submit counts as a failure from its deadline.
        until = await retry_at(db, last, now)
        if until is not None and now < until:
            return {**base, "reason": "cooldown", "retry_at": until.isoformat()}

    pool, _ = await _section_pool(db, above[0])
    if len(pool) < MIN_SECTION_POOL:
        _warn_small_pool(above[0], len(pool))
        return {**base, "reason": "no_questions"}
    pool_ids = {str(question.id) for question in pool}
    seen = await seen_question_times(db, user.id, now)
    if len(pool_ids - seen.keys()) < SECTION_SIZE:
        reopens = _reopens_at(pool_ids, seen)
        return {**base, "reason": "pool_exhausted", "retry_at": reopens.isoformat()}

    return {**base, "available": True, "reason": "ready"}


# --- one sitting, start to finish ----------------------------------------------------
# Routes call these and nothing else, so another paper engine replaces this module's
# paper building and grading without touching them.


class SittingRefused(Exception):
    """A request the exam turns down; the route answers it with `refusal`. Writes made
    before the refusal (an expiry) are kept: the route commits."""

    def __init__(self, status_code: int, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


@dataclass(frozen=True)
class Outcome:
    attempt: LevelExamAttempt
    result_level: str | None
    void: bool
    percent: float
    public_sections: list[dict[str, Any]]
    visible_score: float | None
    n_items: int
    n_correct: int
    retry_at: datetime | None
    change: LevelChange | None


def paper_engine(sections: list[dict[str, Any]] | None) -> str:
    first = (sections or [{}])[0] or {}
    return str(first.get("engine") or ENGINE)


async def open_sitting(db: AsyncSession, user: User, now: datetime) -> LevelExamAttempt:
    """The open sitting, or a new one. Never commits."""
    # User row first: two starts at once must not both see "ready"; the second waits
    # here, then finds the first one's sitting and resumes it.
    await lock_users(db, user.id)
    last = await latest_attempt(db, user.id)
    if last is not None and last.status == "in_progress" and is_past_deadline(last, now):
        last.status = "expired"  # never submitted; `submitted_at` stays empty
        await _fix_retry_at(db, last, now)
        await db.flush()
    gate = await eligibility(db, user, now=now)
    if gate["reason"] == "in_progress":
        attempt = await db.get(LevelExamAttempt, UUID(gate["attempt_id"]))
        if attempt is None:
            # The open sitting was deleted between the gate and this read (account cleanup).
            raise SittingRefused(409, "Level exam sitting changed, try again", {"reason": "retry"})
        return attempt
    if not gate["available"]:
        raise SittingRefused(403, f"Level exam unavailable: {gate['reason']}", gate)

    from_level = rank_proficiency_level(user)
    sections = await build_paper(db, from_level, seen=await seen_question_ids(db, user.id, now))
    if not sections:
        raise SittingRefused(
            409, "Level exam unavailable: no_questions", {**gate, "available": False, "reason": "no_questions"}
        )
    question_count = sum(len(section["question_ids"]) for section in sections)
    attempt = LevelExamAttempt(
        user_id=user.id,
        from_level=from_level,
        sections=sections,
        answers={},
        status="in_progress",
        started_at=now,
        expires_at=now + timedelta(seconds=SECONDS_PER_QUESTION * question_count),
    )
    db.add(attempt)
    await db.flush()
    await _record_shown(db, attempt)
    await db.flush()
    return attempt


async def lock_sitting(db: AsyncSession, user: User, attempt_id: UUID) -> LevelExamAttempt | None:
    """The learner's own sitting under lock (user row first, then the sitting), or None."""
    await lock_users(db, user.id)
    attempt = await lock_row(db, LevelExamAttempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        return None
    return attempt


async def paper_view(db: AsyncSession, attempt: LevelExamAttempt) -> dict[str, Any]:
    """What the learner sees while sitting: no answer, no explanation."""
    questions = await load_questions(db, attempt.sections)
    return {
        "attempt_id": str(attempt.id),
        "status": attempt.status,
        "engine": paper_engine(attempt.sections),
        "from_level": attempt.from_level,
        "started_at": attempt.started_at.isoformat(),
        "expires_at": attempt.expires_at.isoformat(),
        "answers": attempt.answers or {},
        "sections": [
            {
                "level": section["level"],
                "pass_percent": section["pass_percent"],
                "questions": [
                    public_question(questions[question_id], section["level"])
                    for question_id in section["question_ids"]
                    if question_id in questions
                ],
            }
            for section in attempt.sections
        ],
    }


async def close_sitting(
    db: AsyncSession, user: User, attempt: LevelExamAttempt, answers: dict[str, Any], now: datetime
) -> Outcome:
    """Grade a locked, open sitting. Passing certifies the highest level reached through an
    unbroken run of passed sections; failing changes nothing and starts the cooldown; a
    submit after the deadline closes it as expired (SittingRefused 410). Never commits;
    the caller runs `publish_level_change(outcome.change)` after its commit."""
    if is_past_deadline(attempt, now):
        attempt.status = "expired"
        attempt.submitted_at = now
        await db.flush()
        until = await _fix_retry_at(db, attempt, now)
        raise SittingRefused(
            410, "Exam time is over", {"reason": "expired", "retry_at": until.isoformat() if until else None}
        )

    questions = await load_questions(db, attempt.sections)
    result_level, section_scores, percent = grade(attempt.sections, questions, answers)
    attempt.answers = answers
    attempt.status = "submitted"
    attempt.submitted_at = now
    attempt.result_level = result_level
    attempt.section_scores = section_scores
    attempt.score = percent
    await _record_answers(db, attempt, questions, answers)
    await db.flush()

    n_items = sum(section["total"] for section in section_scores)
    n_correct = sum(section["correct"] for section in section_scores)
    public = mark_hidden(attempt.sections, section_scores)
    visible = visible_percent(attempt.sections, section_scores)
    void = is_void(section_scores)
    if void:
        return Outcome(attempt, None, True, percent, public, visible, n_items, n_correct, None, None)

    change = None
    profile = await get_or_create_profile(db, user)
    if result_level is not None:
        working = normalise_level(user.level) or "A1"
        if level_index(result_level) > level_index(working):
            working = result_level
        change = await apply_level_change(
            db, user, profile, source="exam", working=working, certified=result_level, score=percent
        )
    db.add(
        LevelAssessmentTest(
            user_id=user.id,
            test_type="promotion",
            assessed_level=result_level or attempt.from_level,
            overall_score=percent,
            skill_scores={},
            questions_count=n_items,
            correct_count=n_correct,
            time_taken_seconds=int((now - as_utc(attempt.started_at)).total_seconds()),
            started_at=attempt.started_at,
            completed_at=now,
            level_changed=change is not None and change.certified_changed,
            previous_level=attempt.from_level,
        )
    )
    until = await _fix_retry_at(db, attempt, now)
    return Outcome(attempt, result_level, False, percent, public, visible, n_items, n_correct, until, change)


def outcome_view(outcome: Outcome, user: User) -> dict[str, Any]:
    view = {
        "attempt_id": str(outcome.attempt.id),
        "passed": outcome.result_level is not None,
        "result_level": outcome.result_level,
        "from_level": outcome.attempt.from_level,
        "certified_level": rank_proficiency_level(user),
        "level": user.level,
        "level_verified": level_verified(user),
        "score": outcome.visible_score,
        "sections": outcome.public_sections,
        "retry_at": outcome.retry_at.isoformat() if outcome.retry_at else None,
    }
    if outcome.void:
        view["void"] = True
    return view


async def review_view(db: AsyncSession, attempt: LevelExamAttempt) -> dict[str, Any]:
    """A closed sitting, with the right answers and explanations for passed sections only:
    a failed section's key would be the study guide for retaking that level."""
    questions = await load_questions(db, attempt.sections)
    answers = attempt.answers or {}
    shown = revealed_levels(attempt.sections, attempt.section_scores)
    until = await retry_at(db, attempt)
    review = []
    for section in attempt.sections:
        revealed = section["level"] in shown
        for question_id in section["question_ids"]:
            question = questions.get(question_id)
            if question is None:
                continue
            given = answer_text(question, answers.get(question_id))
            item = {**public_question(question, section["level"]), "your_answer": given, "hidden": not revealed}
            if revealed:
                correct = correct_option(question)
                item.update(
                    correct_answer=correct,
                    is_correct=given is not None and normalise_answer(given) == normalise_answer(correct),
                    explanation=question.explanation,
                )
            review.append(item)
    return {
        "attempt_id": str(attempt.id),
        "status": attempt.status,
        "from_level": attempt.from_level,
        "result_level": attempt.result_level,
        "score": visible_percent(attempt.sections, attempt.section_scores),
        "sections": mark_hidden(attempt.sections, attempt.section_scores),
        "retry_at": until.isoformat() if until else None,
        "questions": review,
    }


# --- support: an admin may excuse a failed sitting -----------------------------------


async def excuse_sitting(
    db: AsyncSession, user_id: UUID, attempt_id: UUID, now: datetime
) -> LevelExamAttempt:
    """Mark a failed or lapsed sitting `excused` (e.g. the app crashed mid-exam): it no
    longer counts toward the cooldown. Its questions stay seen; a lapsed sitting keeps
    `submitted_at` empty (it was never submitted). Never commits; the route writes the
    audit row with the reason."""
    await lock_users(db, user_id)
    attempt = await lock_row(db, LevelExamAttempt, attempt_id)
    if attempt is None or attempt.user_id != user_id:
        raise SittingRefused(404, "Exam attempt not found", {"reason": "not_found"})
    if not is_failure(attempt, now):
        raise SittingRefused(409, "Only a failed or lapsed sitting can be excused", {"reason": "not_a_failure"})
    attempt.status = "excused"
    attempt.retry_at = None
    await db.flush()
    # One failure fewer in the run can shorten the wait the latest sitting started.
    last = await latest_attempt(db, user_id)
    if last is not None and last.status != "in_progress":
        await _fix_retry_at(db, last, now)
    return attempt


async def sittings_for_support(
    db: AsyncSession, user_id: UUID, now: datetime, limit: int = 20
) -> dict[str, Any]:
    """Recent sittings for the admin support view: no questions, no answers."""
    rows = (
        await db.execute(
            select(LevelExamAttempt)
            .where(LevelExamAttempt.user_id == user_id)
            .order_by(desc(LevelExamAttempt.started_at))
            .limit(limit)
        )
    ).scalars().all()
    latest_until = await retry_at(db, rows[0], now) if rows else None
    return {
        "retry_at": latest_until.isoformat() if latest_until and now < latest_until else None,
        "sittings": [
            {
                "id": str(row.id),
                "status": row.status,
                "engine": paper_engine(row.sections),
                "from_level": row.from_level,
                "result_level": row.result_level,
                "levels": [section.get("level") for section in row.sections or []],
                "started_at": as_utc(row.started_at).isoformat(),
                "submitted_at": as_utc(row.submitted_at).isoformat() if row.submitted_at else None,
                "excusable": is_failure(row, now),
            }
            for row in rows
        ],
    }
