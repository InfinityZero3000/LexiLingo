"""Rules of the learning-effectiveness study, kept free of I/O so they can be tested and replayed.

``stratified_assignment`` is also what the randomisation test re-draws: the
p-value is only exact if it re-runs the very procedure that assigned the arms,
so the procedure is versioned (``ASSIGNMENT_PROCEDURE``) and stored per learner.
"""

from __future__ import annotations

import hashlib
import random
import secrets
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from app.models.content import QuestionItem
from app.services.learner_state import STUDY_CONCEPT_PREFIX
from app.services.learning_effectiveness_eval import ProductionItem, grade_production
from app.services.learning_eval_practice_bank import PRACTICE_BANK_VERSION
from app.services.level_exam_service import answer_text, correct_option, normalise_answer

CONSENT_VERSION = "2026-12-v1"
ITEM_BANK_VERSION = f"papers-v2+{PRACTICE_BANK_VERSION}"
# The replay re-runs Python's ``random`` with the stored seed, so the interpreter
# version is part of the procedure.
ASSIGNMENT_PROCEDURE = f"strat-skill-pre-v2/py{sys.version_info.major}.{sys.version_info.minor}"

POST_OPENS_AFTER = timedelta(days=7)
POST_CLOSES_AFTER = timedelta(days=10)
# Practice the day before the Post-test would measure same-day recall, not retention.
PRACTICE_STOPS_BEFORE_POST = timedelta(hours=24)
SECONDS_PER_ITEM = 90

PRACTICE, CONTROL = "practice", "control"
EVAL_CONCEPT_PREFIX = STUDY_CONCEPT_PREFIX
TYPED_TYPES = {"fill_blank"}


def eval_concept_id(concept: str) -> str:
    return f"{EVAL_CONCEPT_PREFIX}{concept}"


def tag_value(question: QuestionItem, key: str) -> str | None:
    prefix = f"{key}:"
    for tag in question.tags or []:
        if isinstance(tag, str) and tag.startswith(prefix):
            return tag[len(prefix):]
    return None


def is_typed(question: QuestionItem) -> bool:
    return (question.question_type or "").lower() in TYPED_TYPES


def grade_item(question: QuestionItem, response: Any) -> bool:
    """Server-side grade for one paper item; anything unreadable counts as wrong."""
    if is_typed(question):
        answer = question.answer if isinstance(question.answer, dict) else {}
        accepted = tuple(str(a) for a in answer.get("accepted") or ())
        if not accepted:
            return False
        item = ProductionItem(question.prompt, accepted, str(answer.get("prefix") or ""))
        return grade_production(item, response if isinstance(response, str) else None)
    right = correct_option(question)
    given = answer_text(question, response)
    return right is not None and given is not None and normalise_answer(given) == normalise_answer(right)


def public_item(question: QuestionItem) -> dict[str, Any]:
    """What the learner sees: never the answer, the explanation or the concept tag."""
    typed = is_typed(question)
    return {
        "id": str(question.id),
        "type": "typed" if typed else "multiple_choice",
        "prompt": question.prompt,
        "options": [] if typed else [str(o) for o in (question.options or [])],
    }


def question_from_snapshot(snapshot: Mapping[str, Any]) -> QuestionItem:
    """A transient (never added to a session) item rebuilt from what was sat, for grading."""
    tags = ["learning_eval"]
    if snapshot.get("concept_id"):
        tags.append(f"concept_id:{snapshot['concept_id']}")
    if snapshot.get("skill"):
        tags.append(f"skill:{snapshot['skill']}")
    return QuestionItem(
        id=snapshot["id"],
        prompt=snapshot["prompt"],
        question_type="fill_blank" if snapshot.get("type") == "typed" else "mcq",
        options=snapshot.get("options"),
        answer=snapshot.get("answer"),
        explanation=snapshot.get("explanation"),
        tags=tags,
    )


def display_answer(snapshot: Mapping[str, Any]) -> str | None:
    if snapshot.get("type") == "typed":
        accepted = (snapshot.get("answer") or {}).get("accepted") or []
        return str(accepted[0]) if accepted else None
    return correct_option(question_from_snapshot(snapshot))


def form_hash(question_ids: Iterable[str]) -> str:
    return hashlib.sha256("|".join(question_ids).encode()).hexdigest()


def concept_scores(
    questions: Iterable[QuestionItem], item_scores: Mapping[str, float]
) -> dict[str, float]:
    """Mean item score per concept (0, 0.5 or 1 with two items per concept)."""
    by_concept: dict[str, list[float]] = defaultdict(list)
    for q in questions:
        concept = tag_value(q, "concept_id")
        if concept is not None and str(q.id) in item_scores:
            by_concept[concept].append(float(item_scores[str(q.id)]))
    return {c: sum(v) / len(v) for c, v in by_concept.items()}


def new_assignment_seed() -> int:
    """Fits the Integer column."""
    return secrets.randbelow(2**31 - 1)


def stratified_assignment(
    concept_skill: Mapping[str, str],
    pre_concept_score: Mapping[str, float],
    seed: int,
) -> dict[str, str]:
    """Split one learner's concepts into practice/control, balanced within skill × Pre-score.

    Each stratum is shuffled and halved. Strata with an odd count leave one
    concept each; *all* leftovers are pooled, shuffled, and alternated from a
    random first arm, so the two arms never differ in size by more than one.
    (v1 alternated leftovers in stratum order from one coin flip, which left
    a learner only two possible leftover patterns — a randomisation test needs
    the procedure to have many outcomes to be worth anything.)

    Deterministic in ``seed``. Every concept must have a Pre score: a concept
    with no Pre item has no baseline, and treating it as 0 would invent one.
    """
    missing = sorted(set(concept_skill) - set(pre_concept_score))
    if missing:
        raise ValueError(f"No Pre-test score for: {', '.join(missing)}")
    rng = random.Random(seed)
    strata: dict[tuple[str, float], list[str]] = defaultdict(list)
    for concept in sorted(concept_skill):
        strata[(concept_skill[concept], round(pre_concept_score[concept], 2))].append(concept)

    assignment: dict[str, str] = {}
    leftovers: list[str] = []
    for key in sorted(strata):
        members = strata[key][:]
        rng.shuffle(members)
        half = len(members) // 2
        for concept in members[:half]:
            assignment[concept] = PRACTICE
        for concept in members[half : 2 * half]:
            assignment[concept] = CONTROL
        if len(members) % 2:
            leftovers.append(members[-1])
    rng.shuffle(leftovers)
    first = rng.choice((PRACTICE, CONTROL))
    second = CONTROL if first == PRACTICE else PRACTICE
    for i, concept in enumerate(leftovers):
        assignment[concept] = first if i % 2 == 0 else second
    return assignment


def assignment_inputs(
    concept_skill: Mapping[str, str], pre_concept_score: Mapping[str, float]
) -> dict[str, dict[str, Any]]:
    """What the assignment was drawn from, stored so a replay never re-reads mutable rows."""
    return {c: {"skill": concept_skill[c], "pre_score": pre_concept_score[c]} for c in sorted(concept_skill)}


def item_snapshot(question: QuestionItem) -> dict[str, Any]:
    """The item exactly as it was sat, including its answer: graded and analysed from this, not the live row."""
    return {
        "id": str(question.id),
        "prompt": question.prompt,
        "type": "typed" if is_typed(question) else "multiple_choice",
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "concept_id": tag_value(question, "concept_id"),
        "skill": tag_value(question, "skill"),
    }


def snapshot_hash(snapshots: Iterable[Mapping[str, Any]]) -> str:
    import json

    payload = json.dumps(list(snapshots), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def post_window(pre_submitted_at: datetime) -> tuple[datetime, datetime]:
    return pre_submitted_at + POST_OPENS_AFTER, pre_submitted_at + POST_CLOSES_AFTER


def practice_open(pre_submitted_at: datetime, now: datetime) -> bool:
    opens, _ = post_window(pre_submitted_at)
    return pre_submitted_at <= now < opens - PRACTICE_STOPS_BEFORE_POST


def study_phase(
    *,
    enrolled: bool,
    withdrawn: bool,
    void: bool,
    pre_status: str | None,
    pre_submitted_at: datetime | None,
    post_status: str | None,
    now: datetime,
    pre_expires_at: datetime | None = None,
    post_expires_at: datetime | None = None,
) -> str:
    """The learner's next step: consent, pre, practice, wait, post, done, withdrawn or void.

    ``void`` is a lapsed Pre-test: it cannot be re-sat (the learner has seen the
    paper), so that learner is out of the study rather than re-randomised. A
    sitting still marked in progress past its deadline counts as lapsed, so the
    phase never depends on a sweep having run.

    The Post-test stays open after ``POST_CLOSES_AFTER``: a late sitting is
    still graded and flagged ``late``, and the analysis reports it separately —
    dropping it would turn a late learner into missing data.
    """
    def lapsed(status: str | None, expires_at: datetime | None) -> bool:
        return status == "expired" or (status == "in_progress" and expires_at is not None and now > expires_at)

    if not enrolled:
        return "consent"
    if withdrawn:
        return "withdrawn"
    if void or lapsed(pre_status, pre_expires_at):
        return "void"
    if pre_status != "submitted" or pre_submitted_at is None:
        return "pre"
    if post_status == "submitted" or lapsed(post_status, post_expires_at):
        return "done"
    opens, _ = post_window(pre_submitted_at)
    if now >= opens:
        return "post"
    return "practice" if practice_open(pre_submitted_at, now) else "wait"
