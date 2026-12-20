"""Does the shadow rubric grade agree with people, and how often does it abstain?

Pure metrics first, then the two database readers. The gate numbers are the ones the plan
proposed (MAE <= 10 of 100, weighted kappa >= 0.70, false passes <= 2%); they are a
starting point to be revised once there is data, never a reason to switch the grade on.
The false-pass gate uses the upper Wilson bound, so with zero errors it still needs ~190 human-failed
samples before 2% can be shown; a small sample reports 'inconclusive' rather than a pass.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.real_users import real_user_clause
from app.models.course import Course, Lesson
from app.models.progress import LessonAttempt, QuestionAttempt
from app.models.rbac import Role
from app.models.user import User
from app.services.learning_effectiveness_eval import bootstrap_mean_ci, wilson_interval

WRITING_CRITERIA = ("task_fulfilment", "coherence", "grammar", "vocabulary")
MAX_TOTAL = 3 * len(WRITING_CRITERIA)
PASS_SCORE = 70.0
GATE_MAE = 10.0
GATE_KAPPA = 0.70
GATE_FALSE_PASS = 0.02
MIN_LABELLED = 60
MAX_RATER_GAP = 2


@dataclass(frozen=True, slots=True)
class GradeRow:
    skill: str
    cefr: str
    score: float | None
    abstain: bool
    reason: str | None
    passed: bool | None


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


@dataclass(frozen=True, slots=True)
class LabelledItem:
    ai_score: float
    ai_passed: bool
    rater_a: int
    rater_b: int


@dataclass(frozen=True, slots=True)
class AgreementReport:
    n: int
    rater_kappa: float | None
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
    totals_a = [i.rater_a for i in items]
    totals_b = [i.rater_b for i in items]
    consensus = [consensus_total(i.rater_a, i.rater_b) for i in items]
    human_scores = [total_to_score(c) for c in consensus]
    errors = [abs(i.ai_score - h) for i, h in zip(items, human_scores, strict=True)]
    mae, mae_low, mae_high = bootstrap_mean_ci(errors, seed=seed)

    ai_totals = [round(i.ai_score * MAX_TOTAL / 100) for i in items]
    kappa_vs_human = quadratic_weighted_kappa(ai_totals, [round(c) for c in consensus], 0, MAX_TOTAL)
    rater_kappa = quadratic_weighted_kappa(totals_a, totals_b, 0, MAX_TOTAL)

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


def coverage_report(rows: Sequence[GradeRow]) -> dict[str, Any]:
    abstained = [r for r in rows if r.abstain]
    graded = [r for r in rows if not r.abstain and r.score is not None]
    low, high = wilson_interval(len(abstained), len(rows))
    by_cell: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in graded:
        by_cell[(r.skill, r.cefr)].append(r.score)  # type: ignore[arg-type]
    return {
        "n": len(rows),
        "graded": len(graded),
        "abstained": len(abstained),
        "abstain_rate": len(abstained) / len(rows) if rows else None,
        "abstain_ci": [low, high] if rows else None,
        "abstain_reasons": dict(Counter(r.reason or "unknown" for r in abstained)),
        "by_skill_cefr": [
            {
                "skill": skill,
                "cefr": cefr,
                "n": len(scores),
                "mean_score": sum(scores) / len(scores),
                "pass_rate": sum(1 for s in scores if s >= PASS_SCORE) / len(scores),
            }
            for (skill, cefr), scores in sorted(by_cell.items())
        ],
    }


def pseudonym(user_id: object, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{user_id}".encode()).hexdigest()[:12]


def row_from_grade(skill: str, cefr: str, grade: dict[str, Any]) -> GradeRow:
    abstain = bool(grade.get("abstain"))
    score = grade.get("score")
    valid = isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score)
    return GradeRow(
        skill=skill,
        cefr=cefr,
        score=float(score) if valid and not abstain else None,
        abstain=abstain or not valid,
        reason=grade.get("abstain_reason") if abstain else (None if valid else "invalid_score"),
        passed=bool(grade.get("pass")) if valid and not abstain else None,
    )


def _real_learners():
    test_users = select(User.id).join(Role, User.role_id == Role.id).where(Role.slug == "test")
    return (real_user_clause(), User.id.not_in(test_users))


async def load_graded_attempts(db: AsyncSession, since: datetime, until: datetime) -> list[dict[str, Any]]:
    """One dict per stored shadow grade, with the context a rater or a report needs."""
    rows = (
        await db.execute(
            select(QuestionAttempt, Course.level, LessonAttempt.user_id, LessonAttempt.lesson_id, Lesson.content)
            .join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id)
            .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
            .join(Course, Course.id == Lesson.course_id)
            .join(User, User.id == LessonAttempt.user_id)
            .where(
                QuestionAttempt.productive_grade.is_not(None),
                QuestionAttempt.productive_graded_at >= since,
                QuestionAttempt.productive_graded_at < until,
                *_real_learners(),
            )
        )
    ).all()
    out = []
    for qa, level, user_id, lesson_id, content in rows:
        grade = qa.productive_grade
        if not isinstance(grade, dict):
            continue
        exercises = content.get("exercises") if isinstance(content, dict) else None
        exercise = next(
            (e for e in exercises or [] if isinstance(e, dict) and str(e.get("id")) == qa.question_id), {}
        )
        skill = "speaking" if (grade.get("rubric_version") or "").startswith("read-aloud") else "writing"
        out.append(
            {
                "question_attempt_id": str(qa.id),
                "user_id": user_id,
                "lesson_id": str(lesson_id),
                "question_id": qa.question_id,
                "skill": skill,
                "cefr": str(getattr(level, "value", level) or "").upper(),
                "prompt": str(exercise.get("question") or ""),
                "answer": qa.user_answer,
                "grade": grade,
            }
        )
    return out


async def productive_grading_report(db: AsyncSession, since: datetime, until: datetime) -> dict[str, Any]:
    items = await load_graded_attempts(db, since, until)
    rows = [row_from_grade(i["skill"], i["cefr"], i["grade"]) for i in items]
    report = coverage_report(rows)
    report["learners"] = len({i["user_id"] for i in items})
    return report


def asdict_report(report: AgreementReport) -> dict[str, Any]:
    return asdict(report)
