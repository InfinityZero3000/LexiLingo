"""Learning-effectiveness study: schema, practice bank, grading, assignment and phases."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint

from app.core.database import Base
from app.models import LearningEvalAttempt, LearningEvalEnrollment  # noqa: F401 - registers tables
from app.models.content import QuestionItem
from app.services.learning_effectiveness_eval import ISOMORPHIC_CONCEPT_PAIRS, PRODUCTION_ITEMS
from app.services.learning_eval_practice_bank import PRACTICE_ITEMS, PracticeItem, grade_practice
from app.services.learning_eval_study import (
    ASSIGNMENT_PROCEDURE,
    CONTROL,
    PRACTICE,
    assignment_inputs,
    concept_scores,
    eval_concept_id,
    form_hash,
    grade_item,
    item_snapshot,
    new_assignment_seed,
    post_window,
    practice_open,
    public_item,
    snapshot_hash,
    stratified_assignment,
    study_phase,
    tag_value,
)

CONCEPTS = [p.concept_id for p in ISOMORPHIC_CONCEPT_PAIRS]
SKILL = {p.concept_id: p.skill for p in ISOMORPHIC_CONCEPT_PAIRS}
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


# --- practice bank ---------------------------------------------------------------


def _paper_prompts() -> set[str]:
    prompts = set()
    for p in ISOMORPHIC_CONCEPT_PAIRS:
        prompts |= {p.pre_prompt, p.post_prompt}
    for pre, post in PRODUCTION_ITEMS.values():
        prompts |= {pre.prompt, post.prompt}
    return prompts


def test_every_concept_has_two_mcq_and_two_typed_practice_items():
    assert set(PRACTICE_ITEMS) == set(CONCEPTS)
    for concept, items in PRACTICE_ITEMS.items():
        formats = Counter(i.question_format for i in items)
        assert formats == {"multiple_choice": 2, "fill_blank": 2}, concept
        for item in items:
            assert "___" in item.prompt and item.accepted
            if item.options:
                assert len(item.options) == 4 and item.accepted[0] in item.options
            if item.prefix:
                assert f"{item.prefix}___" in item.prompt
                assert all(a.startswith(item.prefix) for a in item.accepted)


def test_no_practice_item_is_a_test_item():
    practice_prompts = [i.prompt for items in PRACTICE_ITEMS.values() for i in items]
    assert len(set(practice_prompts)) == len(practice_prompts)
    assert set(practice_prompts).isdisjoint(_paper_prompts())


def test_grammar_practice_never_rehearses_a_test_answer():
    """Vocabulary drills its target word by design; grammar must teach the rule, not the item."""
    for p in ISOMORPHIC_CONCEPT_PAIRS:
        if p.skill != "grammar":
            continue
        typed_pre, typed_post = PRODUCTION_ITEMS[p.concept_id]
        test_answers = {p.pre_answer, p.post_answer, *typed_pre.accepted, *typed_post.accepted}
        # Articles and modals have one-word answer sets; only the sentence can differ there.
        if p.concept_id in {"grammar.articles", "grammar.modals_obligation"}:
            continue
        for item in PRACTICE_ITEMS[p.concept_id]:
            assert not set(item.accepted) & test_answers, (p.concept_id, item.prompt)


@pytest.mark.parametrize(
    "item,response,expected",
    [
        (PracticeItem("x ___", ("is spoken",), ("speaks", "is spoken", "spoke", "is speaking")), "Is  spoken", True),
        (PracticeItem("x ___", ("is spoken",), ("speaks", "is spoken", "spoke", "is speaking")), "speaks", False),
        (PracticeItem("dead___", ("deadline",), (), "dead"), "line", True),
        (PracticeItem("dead___", ("deadline",), (), "dead"), "date", False),
        (PracticeItem("x ___", ("must",)), None, False),
    ],
)
def test_grade_practice(item, response, expected):
    assert grade_practice(item, response) is expected


# --- paper grading ---------------------------------------------------------------


def _mcq(answer="an", concept="grammar.articles") -> QuestionItem:
    return QuestionItem(
        id=uuid.uuid4(),
        prompt="Choose: ___ hour",
        question_type="mcq",
        options=["a", "an", "the", "—"],
        answer=answer,
        tags=["learning_eval", f"concept_id:{concept}"],
    )


def _typed(concept="vocab.work_deadline") -> QuestionItem:
    return QuestionItem(
        id=uuid.uuid4(),
        prompt="Complete: dead___",
        question_type="fill_blank",
        options=None,
        answer={"accepted": ["deadline"], "prefix": "dead"},
        tags=["learning_eval", f"concept_id:{concept}"],
    )


def test_grade_item_mcq_by_text_or_index():
    q = _mcq()
    assert grade_item(q, "an") and grade_item(q, " AN ") and grade_item(q, 1)
    assert not grade_item(q, "a") and not grade_item(q, 7) and not grade_item(q, None)


def test_grade_item_typed():
    q = _typed()
    assert grade_item(q, "deadline") and grade_item(q, "line")
    assert not grade_item(q, "date") and not grade_item(q, 3)
    broken = _typed()
    broken.answer = {"accepted": []}
    assert not grade_item(broken, "deadline")


def test_public_item_hides_answer_and_concept():
    for q in (_mcq(), _typed()):
        shown = public_item(q)
        assert set(shown) == {"id", "type", "prompt", "options"}
        assert tag_value(q, "concept_id") not in str(shown)
    typed = public_item(_typed())
    assert typed["options"] == [] and typed["type"] == "typed"
    assert "deadline" not in str(typed)  # the accepted answer never leaves the server
    assert public_item(_mcq())["type"] == "multiple_choice"


def test_concept_scores_average_the_items_of_a_concept():
    a1, a2, b1 = _mcq(concept="grammar.articles"), _typed(concept="grammar.articles"), _typed()
    scores = {str(a1.id): 1.0, str(a2.id): 0.0, str(b1.id): 1.0}
    assert concept_scores([a1, a2, b1], scores) == {"grammar.articles": 0.5, "vocab.work_deadline": 1.0}


def test_form_hash_depends_on_order_and_ids():
    assert form_hash(["a", "b"]) == form_hash(["a", "b"]) != form_hash(["b", "a"])


# --- stratified assignment -------------------------------------------------------


def _pre(seed: int) -> dict[str, float]:
    import random

    rng = random.Random(seed)
    return {c: rng.choice((0.0, 0.5, 1.0)) for c in CONCEPTS}


@pytest.mark.parametrize("seed", range(25))
def test_assignment_is_balanced_overall_and_within_every_stratum(seed):
    pre = _pre(seed)
    arms = stratified_assignment(SKILL, pre, seed)
    assert set(arms) == set(CONCEPTS) and set(arms.values()) <= {PRACTICE, CONTROL}
    counts = Counter(arms.values())
    assert abs(counts[PRACTICE] - counts[CONTROL]) <= 1
    strata: dict[tuple[str, float], Counter] = {}
    for c, arm in arms.items():
        strata.setdefault((SKILL[c], pre[c]), Counter())[arm] += 1
    for stratum in strata.values():
        assert abs(stratum[PRACTICE] - stratum[CONTROL]) <= 1


def test_assignment_is_reproducible_from_its_seed_and_varies_across_seeds():
    pre = _pre(3)
    assert stratified_assignment(SKILL, pre, 42) == stratified_assignment(SKILL, pre, 42)
    draws = {tuple(sorted(stratified_assignment(SKILL, pre, s).items())) for s in range(50)}
    assert len(draws) > 20


def test_leftovers_are_randomised_not_tied_to_stratum_order():
    """Six singleton strata: every concept is a leftover. v1 alternated them in stratum
    order from one coin flip — two possible assignments; any 3-of-6 split must be reachable."""
    skill = {f"c{i}": f"s{i}" for i in range(6)}
    pre = {c: 0.0 for c in skill}
    patterns = {tuple(sorted(stratified_assignment(skill, pre, s).items())) for s in range(500)}
    assert len(patterns) == 20  # C(6, 3)
    for arms in (stratified_assignment(skill, pre, s) for s in range(50)):
        assert Counter(arms.values()) == {PRACTICE: 3, CONTROL: 3}


def test_a_concept_without_a_pre_score_is_refused_not_scored_zero():
    pre = _pre(1)
    del pre[CONCEPTS[0]]
    with pytest.raises(ValueError, match=CONCEPTS[0]):
        stratified_assignment(SKILL, pre, 7)


def test_assignment_inputs_and_seed_are_storable():
    pre = _pre(2)
    stored = assignment_inputs(SKILL, pre)
    replay_skill = {c: v["skill"] for c, v in stored.items()}
    replay_pre = {c: v["pre_score"] for c, v in stored.items()}
    assert stratified_assignment(replay_skill, replay_pre, 99) == stratified_assignment(SKILL, pre, 99)
    assert all(0 <= new_assignment_seed() < 2**31 for _ in range(100))
    assert ASSIGNMENT_PROCEDURE.startswith("strat-skill-pre-v2/py3.")


def test_item_snapshot_keeps_the_answer_and_its_hash_tracks_content():
    q = _typed()
    snap = item_snapshot(q)
    assert snap["answer"] == {"accepted": ["deadline"], "prefix": "dead"}
    assert snap["concept_id"] == "vocab.work_deadline" and snap["type"] == "typed"
    before = snapshot_hash([snap])
    q.prompt = "Complete: dead___ (edited)"
    assert snapshot_hash([item_snapshot(q)]) != before


def test_eval_concepts_are_namespaced():
    assert eval_concept_id("grammar.articles") == "eval:grammar.articles"


# --- timeline and phases ---------------------------------------------------------


def test_practice_stops_a_day_before_the_post_test_opens():
    opens, closes = post_window(T0)
    assert (opens - T0, closes - T0) == (timedelta(days=7), timedelta(days=10))
    assert practice_open(T0, T0)
    assert practice_open(T0, T0 + timedelta(days=5, hours=23))
    assert not practice_open(T0, T0 + timedelta(days=6))
    assert not practice_open(T0, T0 - timedelta(seconds=1))


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"enrolled": False}, "consent"),
        ({"withdrawn": True}, "withdrawn"),
        ({"pre_status": "expired"}, "void"),
        ({"void": True}, "void"),
        ({"pre_status": None}, "pre"),
        ({"pre_status": "in_progress"}, "pre"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "now": T0 + timedelta(days=2)}, "practice"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "now": T0 + timedelta(days=6, hours=1)}, "wait"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "now": T0 + timedelta(days=7)}, "post"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "now": T0 + timedelta(days=12)}, "post"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "post_status": "submitted"}, "done"),
        ({"pre_status": "submitted", "pre_submitted_at": T0, "post_status": "expired"}, "done"),
        # an in-progress sitting past its deadline is lapsed even before any sweep marks it
        ({"pre_status": "in_progress", "pre_expires_at": T0 - timedelta(minutes=1)}, "void"),
        ({"pre_status": "in_progress", "pre_expires_at": T0 + timedelta(minutes=1)}, "pre"),
        (
            {
                "pre_status": "submitted",
                "pre_submitted_at": T0 - timedelta(days=8),
                "post_status": "in_progress",
                "post_expires_at": T0 - timedelta(minutes=1),
            },
            "done",
        ),
    ],
)
def test_study_phase(kwargs, expected):
    base = {
        "enrolled": True,
        "withdrawn": False,
        "void": False,
        "pre_status": None,
        "pre_submitted_at": None,
        "post_status": None,
        "now": T0,
    }
    assert study_phase(**{**base, **kwargs}) == expected


# --- schema ----------------------------------------------------------------------


def test_schema_constrains_one_enrollment_and_one_sitting_per_form():
    enrollments = Base.metadata.tables["learning_eval_enrollments"]
    attempts = Base.metadata.tables["learning_eval_attempts"]
    uniques = {
        t.name: {frozenset(c.columns.keys()) for c in t.constraints if isinstance(c, UniqueConstraint)}
        for t in (enrollments, attempts)
    }
    assert frozenset({"user_id"}) in uniques["learning_eval_enrollments"]
    assert frozenset({"user_id", "form"}) in uniques["learning_eval_attempts"]
    checks = {c.name for t in (enrollments, attempts) for c in t.constraints if isinstance(c, CheckConstraint)}
    assert {
        "ck_learning_eval_enrollments_status",
        "ck_learning_eval_attempts_form",
        "ck_learning_eval_attempts_status",
    } <= checks
    for table in (enrollments, attempts):
        fk = next(iter(table.c.user_id.foreign_keys))
        assert fk.target_fullname == "users.id" and fk.ondelete == "CASCADE"


def test_migration_creates_the_same_tables_and_indexes_as_the_models(monkeypatch):
    path = Path(__file__).parents[1] / "alembic" / "versions" / "e5a7c9b1d3f2_learning_eval_study.py"
    spec = spec_from_file_location("learning_eval_migration_under_test", path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    tables: dict[str, tuple] = {}
    indexes: dict[str, tuple[str, tuple[str, ...]]] = {}
    monkeypatch.setattr(migration.op, "create_table", lambda name, *items, **_: tables.setdefault(name, items))
    monkeypatch.setattr(
        migration.op,
        "create_index",
        lambda name, table, columns, **_: indexes.setdefault(name, (table, tuple(columns))),
    )
    migration.upgrade()

    for name in ("learning_eval_enrollments", "learning_eval_attempts"):
        model = Base.metadata.tables[name]
        migrated_columns = {getattr(item, "name", None) for item in tables[name]} - {None}
        assert migrated_columns >= set(model.c.keys()), name
        model_constraints = {c.name for c in model.constraints if c.name}
        migrated_constraints = {getattr(item, "name", None) for item in tables[name]} - {None}
        assert model_constraints <= migrated_constraints, name
        for index in model.indexes:
            assert indexes[index.name] == (name, tuple(c.name for c in index.columns))
