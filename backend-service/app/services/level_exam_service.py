"""The CEFR promotion exam: who may sit it, what the paper is, how it is graded.

The paper has one section per level above the learner's certified level, as far
as the question bank reaches. A section passes at its exam's `passing_score`;
the result is the highest level reached through an unbroken run of passed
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

import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content import QuestionItem, TestExam
from app.models.proficiency import LevelExamAttempt
from app.models.user import User
from app.services.cefr_level_service import CEFR_LEVELS, level_index
from app.services.question_review import is_ai, is_servable
from app.services.rank_service import rank_proficiency_level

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
COOLDOWN = COOLDOWNS[0]
# A question shown to a learner is not drawn for them again within this window.
REUSE_WINDOW = timedelta(days=30)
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
            LevelExamAttempt.started_at >= now - REUSE_WINDOW,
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
    for level in levels_above(from_level):
        pool, pass_percent = await _section_pool(db, level)
        if len(pool) < MIN_SECTION_POOL:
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
            }
        )
    return sections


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
) -> float:
    """The overall score over the sections whose key is shown."""
    shown = revealed_levels(sections, section_scores)
    visible = [score for score in section_scores or [] if score["level"] in shown]
    correct = sum(int(score.get("correct") or 0) for score in visible)
    total = sum(int(score.get("total") or 0) for score in visible)
    return round(correct * 100 / total, 1) if total else 0.0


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


def is_failure(attempt: LevelExamAttempt, now: datetime) -> bool:
    """Failed, expired, or open past its deadline (never submitted). A void sitting is not."""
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
    one that certified a level. Void sittings neither count nor break the run."""
    rows = (
        await db.execute(
            select(LevelExamAttempt)
            .where(
                LevelExamAttempt.user_id == attempt.user_id,
                LevelExamAttempt.started_at <= attempt.started_at,
            )
            .order_by(desc(LevelExamAttempt.started_at))
            .limit(50)
        )
    ).scalars()
    failures = 0
    for row in rows:
        if row.status == "submitted" and row.result_level is not None:
            break
        if is_failure(row, now):
            failures += 1
    return failures


async def retry_at(
    db: AsyncSession, attempt: LevelExamAttempt, now: datetime | None = None
) -> datetime | None:
    """When a failed or lapsed sitting allows the next one; None if it did not fail."""
    now = now or datetime.now(UTC)
    if not is_failure(attempt, now):
        return None
    ended = attempt.submitted_at or attempt.expires_at
    return as_utc(ended) + cooldown_after(await consecutive_failures(db, attempt, now))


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
        return {**base, "reason": "no_questions"}
    pool_ids = {str(question.id) for question in pool}
    seen = await seen_question_times(db, user.id, now)
    if len(pool_ids - seen.keys()) < SECTION_SIZE:
        reopens = _reopens_at(pool_ids, seen)
        return {**base, "reason": "pool_exhausted", "retry_at": reopens.isoformat()}

    return {**base, "available": True, "reason": "ready"}
