"""Blind labelling of shadow writing grades: what a rater may see, how a rating is stored, the report.

A rater sees the prompt, the CEFR level and the answer, nothing else: not the model's grade, not
the learner, not another rater's label. The model grade is copied into the item at the first rating
so the report can compare later without the attempt, whose grade is pruned after 180 days.
"""

from __future__ import annotations

import random
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cefr import CEFR_LEVEL_SET
from app.core.real_users import analytics_user_clause
from app.core.refusal import refusal
from app.models.productive_label import LABEL_CRITERIA, ProductiveLabel, ProductiveLabelItem
from app.models.progress import LessonAttempt, QuestionAttempt
from app.models.user import User
from app.services.productive_grade_eval import (
    GATE_RATER_KAPPA,
    MIN_DOUBLE_RATED,
    MIN_LABELLED,
    PASS_SCORE,
    LabelledItem,
    agreement_report,
    asdict_report,
    attempt_context,
    current_holdout,
    graded_attempt_select,
    promotion_verdict,
    split_for_user,
)
from app.services.productive_grade_stats import (
    OUTCOME_GRADED,
    outcome_of,
    skill_of_grade,
)

# ponytail: the random pick is drawn from the newest CANDIDATE_WINDOW unrated graded answers; page the query
# when labelling outruns that many.
CANDIDATE_WINDOW = 2000
RATINGS_PER_ITEM = 2


def _eligible_ids(rater_id: uuid.UUID):
    return (
        select(QuestionAttempt.id, QuestionAttempt.productive_grade)
        .join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id)
        .join(User, User.id == LessonAttempt.user_id)
        .where(
            QuestionAttempt.productive_grade.is_not(None),
            QuestionAttempt.productive_graded_at.is_not(None),
            QuestionAttempt.user_answer.is_not(None),
            QuestionAttempt.user_answer != "",
            LessonAttempt.user_id != rater_id,
            analytics_user_clause(),
        )
    )


def _servable(grade: Any) -> bool:
    """A writing grade with a score. Abstains are never served: `labelled_items` drops them from the agreement,
    so a human label on one would be effort that counts for nothing."""
    if not isinstance(grade, dict) or skill_of_grade(grade) != "writing":
        return False
    return outcome_of(grade)[0] == OUTCOME_GRADED


async def _load_attempt(db: AsyncSession, qa_id: uuid.UUID) -> dict[str, Any] | None:
    row = (await db.execute(graded_attempt_select().where(QuestionAttempt.id == qa_id))).first()
    context = attempt_context(*row) if row else None
    if context is None or context["skill"] != "writing" or context["cefr"] not in CEFR_LEVEL_SET:
        return None
    return context


async def eligible_attempt(db: AsyncSession, rater_id: uuid.UUID, qa_id: uuid.UUID) -> dict[str, Any] | None:
    """The attempt as a rater may rate it, or None when it is not a real learner's graded writing answer."""
    known = (await db.execute(_eligible_ids(rater_id).where(QuestionAttempt.id == qa_id))).first()
    if known is None or not _servable(known.productive_grade):
        return None
    return await _load_attempt(db, qa_id)


async def next_for_rater(
    db: AsyncSession, rater_id: uuid.UUID, skip: Sequence[uuid.UUID] = (), rng: random.Random | None = None
) -> dict[str, str] | None:
    """A random unrated answer, so neither the score nor the pass/fail outcome decides what a rater sees.

    The one preference is an answer another rater has rated once, so two raters overlap (rater kappa needs
    pairs). `skip` is what the rater passed over in this sitting, never stored. `rng` is for tests.
    """
    rng = rng or random.Random()
    labelled = select(ProductiveLabelItem.question_attempt_id).join(
        ProductiveLabel, ProductiveLabel.item_id == ProductiveLabelItem.id
    ).where(ProductiveLabelItem.question_attempt_id.is_not(None))
    mine = labelled.where(ProductiveLabel.rater_id == rater_id)
    counted = labelled.group_by(ProductiveLabelItem.question_attempt_id)
    full = counted.having(func.count(ProductiveLabel.id) >= RATINGS_PER_ITEM)
    once = counted.having(func.count(ProductiveLabel.id) == 1)
    rows = (
        await db.execute(
            _eligible_ids(rater_id)
            .where(QuestionAttempt.id.not_in(mine), QuestionAttempt.id.not_in(full), QuestionAttempt.id.not_in(list(skip)))
            .order_by(QuestionAttempt.productive_graded_at.desc())
            .limit(CANDIDATE_WINDOW)
        )
    ).all()
    half_rated = set((await db.execute(once)).scalars())
    pool = [row.id for row in rows if _servable(row.productive_grade)]
    preferred = [i for i in pool if i in half_rated]
    rest = [i for i in pool if i not in half_rated]
    rng.shuffle(preferred)
    rng.shuffle(rest)
    for qa_id in (*preferred, *rest):
        context = await _load_attempt(db, qa_id)
        if context is not None:
            return {
                "question_attempt_id": context["question_attempt_id"],
                "cefr": context["cefr"],
                "prompt": context["prompt"],
                "answer": context["answer"],
            }
    return None


def _not_available():
    return refusal(404, "This answer is not available for rating", {"reason": "not_available"})


async def rate(
    db: AsyncSession, rater_id: uuid.UUID, qa_id: uuid.UUID, scores: dict[str, int | None], unratable: bool, note: str | None
) -> None:
    context = await eligible_attempt(db, rater_id, qa_id)
    if context is None:
        raise _not_available()
    item = await db.scalar(select(ProductiveLabelItem).where(ProductiveLabelItem.question_attempt_id == qa_id))
    if item is None:
        item = ProductiveLabelItem(
            question_attempt_id=qa_id,
            user_id=context["user_id"],
            split=split_for_user(context["user_id"]),
            cefr=context["cefr"],
            prompt=context["prompt"],
            answer_text=context["answer"],
            answered_at=context["answered_at"],
            grade=context["grade"],
        )
        try:
            async with db.begin_nested():
                db.add(item)
        except IntegrityError:
            item = await db.scalar(select(ProductiveLabelItem).where(ProductiveLabelItem.question_attempt_id == qa_id))
            if item is None:
                raise _not_available() from None
    already = await db.scalar(
        select(ProductiveLabel.id).where(ProductiveLabel.item_id == item.id, ProductiveLabel.rater_id == rater_id)
    )
    if already is not None:
        raise refusal(409, "You already rated this answer", {"reason": "already_rated"})
    taken = await db.scalar(select(func.count(ProductiveLabel.id)).where(ProductiveLabel.item_id == item.id))
    if (taken or 0) >= RATINGS_PER_ITEM:
        raise refusal(409, "This answer already has its ratings", {"reason": "item_full"})
    db.add(ProductiveLabel(item_id=item.id, rater_id=rater_id, unratable=unratable, note=note, **scores))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise refusal(409, "You already rated this answer", {"reason": "already_rated"}) from None


async def current_versions(db: AsyncSession) -> tuple[str, str] | None:
    """The grader as it runs now, read off its newest writing grade: the backend does not hold the constants."""
    rows = (
        await db.execute(
            select(QuestionAttempt.productive_grade)
            .where(
                QuestionAttempt.productive_graded_at.is_not(None),
                QuestionAttempt.productive_grade.is_not(None),
                QuestionAttempt.productive_grade["rubric_version"].as_string().not_like("read-aloud%"),
            )
            .order_by(QuestionAttempt.productive_graded_at.desc())
            .limit(50)
        )
    ).scalars()
    for grade in rows:
        if isinstance(grade, dict) and skill_of_grade(grade) == "writing" and grade.get("grader_version") and grade.get("rubric_version"):
            return str(grade["grader_version"]), str(grade["rubric_version"])
    return None


async def labelled_items(db: AsyncSession) -> tuple[list[LabelledItem], dict[str, Any]]:
    items = (
        await db.execute(select(ProductiveLabelItem.id, ProductiveLabelItem.split, ProductiveLabelItem.grade))
    ).all()
    labels = (
        await db.execute(
            select(
                ProductiveLabel.item_id, ProductiveLabel.unratable, *(getattr(ProductiveLabel, c) for c in LABEL_CRITERIA)
            ).order_by(ProductiveLabel.created_at, ProductiveLabel.id)
        )
    ).all()
    by_item: dict[uuid.UUID, list] = defaultdict(list)
    for label in labels:
        by_item[label.item_id].append(label)
    counts: dict[str, Any] = {
        "items": len(items),
        "labels": len(labels),
        "unratable": sum(1 for label in labels if label.unratable),
        "double_rated_items": sum(1 for rows in by_item.values() if len(rows) >= RATINGS_PER_ITEM),
        "by_split": {
            split: {
                "items": sum(1 for i in items if i.split == split),
                "labels": sum(len(by_item[i.id]) for i in items if i.split == split),
            }
            for split in ("calibration", "holdout")
        },
    }
    out = []
    for item in items:
        # An abstain has no score to compare with a human's, so it never enters the agreement (and is never served).
        grade = item.grade if isinstance(item.grade, dict) else {}
        outcome, passed, score = outcome_of(grade)
        totals = [sum(getattr(label, c) for c in LABEL_CRITERIA) for label in by_item[item.id] if not label.unratable]
        if outcome != OUTCOME_GRADED or not totals:
            continue
        out.append(
            LabelledItem(
                ai_score=score,
                ai_passed=passed,
                rater_a=totals[0],
                rater_b=totals[1] if len(totals) > 1 else None,
                split=item.split,
                grader_version=grade.get("grader_version"),
                rubric_version=grade.get("rubric_version"),
            )
        )
    return out, counts


async def build_report(db: AsyncSession) -> dict[str, Any]:
    """Aggregates only: no prompt, no answer, no id."""
    items, counts = await labelled_items(db)
    versions = await current_versions(db)
    agreement = None
    if versions is None:
        verdict, reasons = "insufficient", ["no graded writing answers yet"]
    else:
        verdict, reasons = promotion_verdict(items, grader_version=versions[0], rubric_version=versions[1])
        held = current_holdout(items, grader_version=versions[0], rubric_version=versions[1])
        agreement = asdict_report(agreement_report(held)) if held else None
    return {
        "counts": counts,
        "current_versions": {"grader": versions[0], "rubric": versions[1]} if versions else None,
        "agreement": agreement,
        "verdict": verdict,
        "reasons": reasons,
        "thresholds": {
            "min_labelled": MIN_LABELLED,
            "min_double_rated": MIN_DOUBLE_RATED,
            "rater_kappa": GATE_RATER_KAPPA,
            "pass_score": PASS_SCORE,
        },
    }
