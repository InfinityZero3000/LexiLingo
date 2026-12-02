"""Pre-registered within-learner analysis: effect, bootstrap, d_z and the randomisation test."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest

from app.services.learning_effectiveness_eval import ISOMORPHIC_CONCEPT_PAIRS
from app.services.learning_eval_analysis import (
    StudyLearner,
    analyse,
    estimate,
    format_study_markdown,
    learner_effect,
)
from app.services.learning_eval_reminders import POST_LAST_CALL, POST_OPEN, due_kind, reminder_copy
from app.services.learning_eval_study import CONTROL, PRACTICE, stratified_assignment

SKILL = {p.concept_id: p.skill for p in ISOMORPHIC_CONCEPT_PAIRS}


def test_learner_effect_by_hand():
    arms = {"a": PRACTICE, "b": PRACTICE, "c": CONTROL, "d": CONTROL}
    pre = {"a": 0.0, "b": 0.5, "c": 0.0, "d": 0.5}
    post = {"a": 1.0, "b": 1.0, "c": 0.5, "d": 0.5}
    # practice gains 1.0 and 0.5 -> 0.75; control 0.5 and 0 -> 0.25
    assert learner_effect(arms, pre, post) == pytest.approx(0.5)
    assert learner_effect({"a": PRACTICE}, pre, post) is None
    assert learner_effect(arms, pre, post, only=frozenset({"a", "c"})) == pytest.approx(0.5)


def _learner(i: int, effect: float, rng: random.Random) -> StudyLearner:
    pre = {c: rng.choice((0.0, 0.5)) for c in SKILL}
    arms = stratified_assignment(SKILL, pre, rng.randrange(2**31 - 1))
    post = {
        c: min(1.0, max(0.0, pre[c] + rng.choice((0.0, 0.5)) * 0.5 + (effect if arms[c] == PRACTICE else 0.0)))
        for c in SKILL
    }
    return StudyLearner(learner=f"l{i}", assignment=arms, skill=SKILL, pre=pre, post=post)


def test_null_data_gives_no_effect_and_a_large_p():
    rng = random.Random(1)
    learners = []
    for i in range(10):
        pre = {c: rng.choice((0.0, 0.5, 1.0)) for c in SKILL}
        learners.append(
            StudyLearner(f"l{i}", stratified_assignment(SKILL, pre, i), SKILL, pre, dict(pre))
        )
    est = estimate("null", learners, n_boot=500, n_draws=500)
    assert est.mean_effect == 0.0 and est.p_randomization == 1.0


def test_a_planted_effect_is_found():
    rng = random.Random(7)
    learners = [_learner(i, 0.5, rng) for i in range(10)]
    est = estimate("planted", learners, n_boot=1000, n_draws=1000)
    assert est.mean_effect > 0.3
    assert est.ci95_low > 0
    assert est.p_randomization < 0.01
    assert est.d_z > 1


def test_randomisation_test_holds_its_size_under_the_null():
    """Across null datasets with noise, p < 0.05 should happen about 5% of the time."""
    rejections = 0
    for seed in range(40):
        rng = random.Random(1000 + seed)
        learners = [_learner(i, 0.0, rng) for i in range(8)]
        if estimate("null", learners, n_boot=50, n_draws=200, seed=seed).p_randomization < 0.05:
            rejections += 1
    assert rejections <= 6  # 5% of 40 = 2; generous upper bound for Monte Carlo noise


def test_d_z_by_hand():
    def lr(effect: float) -> StudyLearner:
        return StudyLearner("x", {"a": PRACTICE, "b": CONTROL}, {"a": "g", "b": "g"}, {"a": 0.0, "b": 0.0}, {"a": effect, "b": 0.0})

    est = estimate("dz", [lr(0.2), lr(0.4), lr(0.6)], n_boot=200, n_draws=50)
    assert est.mean_effect == pytest.approx(0.4)
    assert est.d_z == pytest.approx(2.0)


def test_analyse_reports_sensitivity_and_descriptives():
    rng = random.Random(3)
    learners = [_learner(i, 0.5, rng) for i in range(6)]
    report = analyse(learners, {"consented": 7, "analysed": 6}, n_boot=200, n_draws=200)
    labels = [e.label for e in report.sensitivity]
    assert labels == ["excluding_concepts_at_ceiling_on_pre", "on_time_post_only"]
    assert report.practice_gain_mean > report.control_gain_mean
    md = format_study_markdown(report)
    assert "primary_itt" in md and "consented: 7" in md
    assert "không phải so sánh lịch ôn FSRS" in md


def test_empty_study_is_reported_not_crashed():
    report = analyse([], {"consented": 0}, n_boot=10, n_draws=10)
    assert report.primary.n_learners == 0 and report.primary.mean_effect is None
    assert "—" in format_study_markdown(report)


T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "offset,expected",
    [
        (timedelta(days=6, hours=23), None),
        (timedelta(days=7), POST_OPEN),
        (timedelta(days=8, hours=23), POST_OPEN),
        (timedelta(days=9), POST_LAST_CALL),
        (timedelta(days=10), None),
    ],
)
def test_reminder_timing(offset, expected):
    assert due_kind(T0, T0 + offset) == expected


def test_reminder_copy_falls_back_to_english():
    assert reminder_copy(POST_OPEN, "vi")[0].startswith("Bài kiểm tra")
    assert reminder_copy(POST_OPEN, "ja") == reminder_copy(POST_OPEN, "en")
    assert reminder_copy(POST_OPEN, None) == reminder_copy(POST_OPEN, "en")



def test_redraws_are_conditioned_like_the_observed_assignment():
    """Two kept concepts, one per arm: a re-draw that empties an arm is drawn again, never scored 0."""
    from app.services.learning_eval_analysis import _redrawn_effect

    pre = {c: 0.0 for c in SKILL}
    concepts = sorted(SKILL)
    keep = frozenset(concepts[:2])
    arms = {c: (PRACTICE if c == concepts[0] else CONTROL) for c in SKILL}
    post = {c: (1.0 if c == concepts[0] else 0.0) for c in SKILL}
    lr = StudyLearner("x", arms, SKILL, pre, post, only=keep)
    rng = random.Random(5)
    values = {_redrawn_effect(lr, rng) for _ in range(300)}
    assert values == {1.0, -1.0}
