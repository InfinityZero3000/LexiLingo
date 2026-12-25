"""Does the shadow rubric grade agree with people, and how often does it abstain?

Pure metrics first, then the query a rater and a report both read through. The gate numbers are the ones the plan
proposed (MAE <= 10 of 100, weighted kappa >= 0.70, false passes <= 2%); they are a
starting point to be revised once there is data, never a reason to switch the grade on.
The false-pass gate uses the upper Wilson bound, so with zero errors it still needs ~190 human-failed
samples before 2% can be shown; a small sample reports 'inconclusive' rather than a pass.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal, NamedTuple

from sqlalchemy import select

from app.core.real_users import analytics_user_clause
from app.models.course import Course, Lesson
from app.models.progress import LessonAttempt, QuestionAttempt
from app.models.user import User
from app.services.learning_effectiveness_eval import bootstrap_mean_ci, wilson_interval
from app.services.productive_grade_stats import skill_of_grade

WRITING_CRITERIA = ("task_fulfilment", "coherence", "grammar", "vocabulary")
MAX_TOTAL = 3 * len(WRITING_CRITERIA)
PASS_SCORE = 70.0
GATE_MAE = 10.0
GATE_KAPPA = 0.70
GATE_FALSE_PASS = 0.02
MIN_LABELLED = 60
MAX_RATER_GAP = 2
MIN_DOUBLE_RATED = 30
MIN_MODEL_PASSED = 30
MIN_HUMAN_FAILED = 30
GATE_RATER_KAPPA = 0.60
SPLIT_SALT = "lexilingo-productive-labels-v1"
HOLDOUT_SHARE = 30


def quadratic_weighted_kappa(a: Sequence[int], b: Sequence[int], low: int, high: int) -> float | None:
    """Cohen's kappa with quadratic weights; None when chance agreement leaves nothing to measure."""
    if len(a) != len(b) or not a:
        raise ValueError("ratings must be non-empty and equally long")
    size = high - low + 1
    if size < 2:
        return None
    observed = [[0.0] * size for _ in range(size)]
    for x, y in zip(a, b, strict=True):
        observed[x - low][y - low] += 1
    n = len(a)
    row = [sum(r) for r in observed]
    col = [sum(observed[i][j] for i in range(size)) for j in range(size)]
    weight = lambda i, j: ((i - j) ** 2) / ((size - 1) ** 2)  # noqa: E731
    num = sum(weight(i, j) * observed[i][j] for i in range(size) for j in range(size))
    den = sum(weight(i, j) * row[i] * col[j] / n for i in range(size) for j in range(size))
    if den == 0:
        return None
    return 1.0 - num / den


def mean_abs_error(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("scores must be non-empty and equally long")
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def human_total(ratings: dict[str, int]) -> int:
    return sum(ratings[c] for c in WRITING_CRITERIA)


def consensus_total(first: int, second: int) -> float:
    return (first + second) / 2


def total_to_score(total: float) -> float:
    return 100.0 * total / MAX_TOTAL


def split_for_user(user_id: uuid.UUID | str) -> Literal["calibration", "holdout"]:
    """By learner and fixed at item creation, so one person's answers never sit on both sides."""
    bucket = int(hashlib.sha256(f"{SPLIT_SALT}:{user_id}".encode()).hexdigest(), 16) % 100
    return "holdout" if bucket < HOLDOUT_SHARE else "calibration"


@dataclass(frozen=True, slots=True)
class LabelledItem:
    ai_score: float
    ai_passed: bool
    rater_a: int
    rater_b: int | None = None
    split: str = "holdout"
    grader_version: str | None = None
    rubric_version: str | None = None


@dataclass(frozen=True, slots=True)
class AgreementReport:
    n: int
    rater_kappa: float | None
    double_rated: int
    rater_disagreements: int
    mae: float
    mae_ci: tuple[float, float]
    kappa_vs_human: float | None
    human_fails: int
    false_passes: int
    false_pass_rate: float | None
    false_pass_ci: tuple[float, float]
    gates: dict[str, bool | None]
    verdict: str


def agreement_report(items: Sequence[LabelledItem], seed: int = 42) -> AgreementReport:
    if not items:
        raise ValueError("no labelled items")
    pairs = [(i.rater_a, i.rater_b) for i in items if i.rater_b is not None]
    totals_a = [a for a, _ in pairs]
    totals_b = [b for _, b in pairs]
    consensus = [i.rater_a if i.rater_b is None else consensus_total(i.rater_a, i.rater_b) for i in items]
    human_scores = [total_to_score(c) for c in consensus]
    errors = [abs(i.ai_score - h) for i, h in zip(items, human_scores, strict=True)]
    mae, mae_low, mae_high = bootstrap_mean_ci(errors, seed=seed)

    ai_totals = [round(i.ai_score * MAX_TOTAL / 100) for i in items]
    kappa_vs_human = quadratic_weighted_kappa(ai_totals, [round(c) for c in consensus], 0, MAX_TOTAL)
    rater_kappa = quadratic_weighted_kappa(totals_a, totals_b, 0, MAX_TOTAL) if pairs else None

    human_fail = [h < PASS_SCORE for h in human_scores]
    fails = sum(human_fail)
    false_passes = sum(1 for i, f in zip(items, human_fail, strict=True) if f and i.ai_passed)
    fp_rate = false_passes / fails if fails else None
    fp_ci = wilson_interval(false_passes, fails)

    enough = len(items) >= MIN_LABELLED
    gates: dict[str, bool | None] = {
        "mae": mae <= GATE_MAE if enough else None,
        "kappa": (kappa_vs_human >= GATE_KAPPA) if enough and kappa_vs_human is not None else None,
        "false_pass": (fp_ci[1] <= GATE_FALSE_PASS) if enough and fails else None,
    }
    if not enough:
        verdict = f"not enough labels ({len(items)} of {MIN_LABELLED}); no decision"
    elif any(g is False for g in gates.values()):
        verdict = "gate failed; keep shadow"
    elif any(g is None for g in gates.values()):
        verdict = "inconclusive; keep shadow"
    else:
        verdict = "gate passed on this sample; still needs a held-out set before it counts"
    return AgreementReport(
        n=len(items),
        rater_kappa=rater_kappa,
        double_rated=len(pairs),
        rater_disagreements=sum(1 for a, b in zip(totals_a, totals_b, strict=True) if abs(a - b) > MAX_RATER_GAP),
        mae=mae,
        mae_ci=(mae_low, mae_high),
        kappa_vs_human=kappa_vs_human,
        human_fails=fails,
        false_passes=false_passes,
        false_pass_rate=fp_rate,
        false_pass_ci=fp_ci,
        gates=gates,
        verdict=verdict,
    )


class PromotionVerdict(NamedTuple):
    verdict: Literal["insufficient", "failed", "inconclusive", "passed"]
    reasons: list[str]


def current_holdout(items: Sequence[LabelledItem], *, grader_version: str, rubric_version: str) -> list[LabelledItem]:
    return [
        i for i in items
        if i.split == "holdout" and i.grader_version == grader_version and i.rubric_version == rubric_version
    ]


def promotion_verdict(items: Sequence[LabelledItem], *, grader_version: str, rubric_version: str) -> PromotionVerdict:
    """Only held-out labels of the grader as it runs now count; one rater can never pass."""
    held = current_holdout(items, grader_version=grader_version, rubric_version=rubric_version)
    if len(held) < MIN_LABELLED:
        return PromotionVerdict("insufficient", [f"{len(held)} of {MIN_LABELLED} labelled held-out items for the current grader"])
    report = agreement_report(held)
    passed_by_model = sum(1 for i in held if i.ai_passed)
    if passed_by_model < MIN_MODEL_PASSED or report.human_fails < MIN_HUMAN_FAILED:
        return PromotionVerdict(
            "insufficient",
            [
                f"{passed_by_model} of {MIN_MODEL_PASSED} held-out answers the grader passed, "
                f"{report.human_fails} of {MIN_HUMAN_FAILED} that people failed: false passes cannot be measured"
            ],
        )
    failed = [name for name, ok in report.gates.items() if ok is False and not (name == "false_pass" and not report.false_passes)]
    if failed:
        return PromotionVerdict("failed", [f"gate failed: {name}" for name in failed])
    reasons = [f"gate not measurable yet: {name}" for name, ok in report.gates.items() if ok is None]
    if report.gates.get("false_pass") is False and not report.false_passes:
        reasons.append("no false pass seen yet, but more human-failed answers are needed to show the rate is at most 2%")
    if report.double_rated < MIN_DOUBLE_RATED:
        reasons.append(f"{report.double_rated} of {MIN_DOUBLE_RATED} items rated by two people")
    elif report.rater_kappa is None or report.rater_kappa < GATE_RATER_KAPPA:
        reasons.append(f"rater agreement below {GATE_RATER_KAPPA}")
    return PromotionVerdict("inconclusive", reasons) if reasons else PromotionVerdict("passed", [])


def _real_learners():
    return (analytics_user_clause(),)


def graded_attempt_select():
    """QuestionAttempt rows with a stored grade, joined to what a rater or a report needs."""
    return (
        select(QuestionAttempt, Course.level, LessonAttempt.user_id, LessonAttempt.lesson_id, Lesson.content)
        .join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id)
        .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
        .join(Course, Course.id == Lesson.course_id)
        .join(User, User.id == LessonAttempt.user_id)
        .where(QuestionAttempt.productive_grade.is_not(None), *_real_learners())
    )


def attempt_context(qa: QuestionAttempt, level: Any, user_id: Any, lesson_id: Any, content: Any) -> dict[str, Any] | None:
    grade = qa.productive_grade
    if not isinstance(grade, dict):
        return None
    exercises = content.get("exercises") if isinstance(content, dict) else None
    exercise = next((e for e in exercises or [] if isinstance(e, dict) and str(e.get("id")) == qa.question_id), {})
    return {
        "question_attempt_id": str(qa.id),
        "user_id": user_id,
        "lesson_id": str(lesson_id),
        "question_id": qa.question_id,
        "skill": skill_of_grade(grade),
        "cefr": str(getattr(level, "value", level) or "").upper(),
        "prompt": str(exercise.get("question") or ""),
        "answer": qa.user_answer,
        "answered_at": qa.created_at,
        "grade": grade,
    }


def asdict_report(report: AgreementReport) -> dict[str, Any]:
    return asdict(report)
