"""Unit tests for learning effectiveness evaluation metrics and isomorphic Pre/Post bank."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services.learner_state import LearnerStateSnapshot, _retrievability, evolve_state
from app.services.learning_effectiveness_eval import (
    ISOMORPHIC_CONCEPT_PAIRS,
    POST_TEST_TITLE,
    PRE_TEST_TITLE,
    LearnerEvalRecord,
    ObservationTrace,
    awaiting_delayed_review,
    delayed_retention,
    weekly_delayed_retention,
    wilson_interval,
    bootstrap_diff_ci,
    bootstrap_mean_ci,
    cohens_d,
    error_recurrence_after_first_error,
    error_recurrence_by_attempt,
    evaluate_calibration,
    evaluate_cohort_comparison,
    evaluate_fsrs_calibration,
    format_report_markdown,
    normalized_learning_gain,
)
from scripts.eval_learning_outcomes import (
    SimConfig,
    fixed_cycle_policy,
    lexilingo_due_policy,
    run_simulation,
    summarize_observed,
)
from scripts.seed_learning_eval_exams import seed_learning_eval_exams


def test_isomorphic_concept_pairs_invariants():
    assert len(ISOMORPHIC_CONCEPT_PAIRS) == 15
    concept_ids = {p.concept_id for p in ISOMORPHIC_CONCEPT_PAIRS}
    assert len(concept_ids) == 15
    for pair in ISOMORPHIC_CONCEPT_PAIRS:
        assert pair.pre_prompt != pair.post_prompt
        assert len(pair.pre_options) == 4
        assert len(pair.post_options) == 4
        assert pair.pre_answer in pair.pre_options
        assert pair.post_answer in pair.post_options


def test_normalized_learning_gain_hake():
    # Pre 40% -> Post 70% => (70 - 40) / (100 - 40) = 0.5
    assert normalized_learning_gain(40.0, 70.0) == pytest.approx(0.5)
    # Ceiling pre=100, post=100 => 0.0
    assert normalized_learning_gain(100.0, 100.0) == pytest.approx(0.0)
    # Negative change: Pre 50% -> Post 40% => (40 - 50) / 50 = -0.2
    assert normalized_learning_gain(50.0, 40.0) == pytest.approx(-0.2)


def test_cohens_d_matches_hand_computation():
    # means 2 and 1, each sample variance 1, pooled SD 1 -> d = 1 exactly
    assert cohens_d([1.0, 2.0, 3.0], [0.0, 1.0, 2.0]) == pytest.approx(1.0)
    assert cohens_d([0.0, 1.0, 2.0], [1.0, 2.0, 3.0]) == pytest.approx(-1.0)
    with pytest.raises(ValueError):
        cohens_d([1.0], [1.0, 2.0])


def test_bootstrap_ci_brackets_the_mean_and_collapses_without_spread():
    mean_val, low, high = bootstrap_mean_ci([0.55, 0.60, 0.50, 0.65, 0.58], n_boot=1000, seed=42)
    assert low <= mean_val <= high
    assert bootstrap_mean_ci([0.4] * 6, n_boot=200) == pytest.approx((0.4, 0.4, 0.4))
    diff, d_low, d_high = bootstrap_diff_ci([0.5] * 5, [0.5] * 5, n_boot=200)
    assert (diff, d_low, d_high) == pytest.approx((0.0, 0.0, 0.0))


T0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def _trace(user: str, concept: str, outcomes: str, gaps: tuple[float, ...] = (1.0, 3.0, 7.0)):
    t, out = T0, []
    for i, ch in enumerate(outcomes):
        out.append(ObservationTrace(user, concept, "correct" if ch == "1" else "incorrect", 1.0, t))
        t += timedelta(days=gaps[min(i, len(gaps) - 1)])
    return out


def test_error_recurrence_unconditional_and_after_first_error():
    traces = _trace("u1", "a", "011") + _trace("u2", "a", "001") + _trace("u3", "a", "111")
    err = error_recurrence_by_attempt(traces)
    assert err[1] == pytest.approx(2 / 3, abs=1e-4)
    assert err[2] == pytest.approx(1 / 3, abs=1e-4)
    assert err[3] == pytest.approx(0.0)
    # Only u1 and u2 erred first; of them, u2 erred again at k=2, nobody at k=3.
    after = error_recurrence_after_first_error(traces)
    assert after == {2: pytest.approx(0.5), 3: pytest.approx(0.0)}


def test_calibration_scores_each_review_before_the_model_sees_it():
    traces = _trace("u1", "a", "10", gaps=(4.0,))
    first = evolve_state(LearnerStateSnapshot(), "correct", 1.0, T0)
    r = _retrievability(4.0, first.stability_days)

    cal = evaluate_calibration(traces)
    assert cal.n_predictions == 1  # the first answer has no history to predict from
    assert cal.score("fsrs_retrievability").brier == pytest.approx(round(r**2, 4))
    assert cal.score("mastery_decayed").brier == pytest.approx(round((first.mastery_probability * r) ** 2, 4))
    # running accuracy after one correct answer: (1 + 1) / (1 + 2)
    assert cal.score("running_accuracy").brier == pytest.approx(round((2 / 3) ** 2, 4))
    assert evaluate_fsrs_calibration(traces) == cal.score("fsrs_retrievability").brier


def test_brier_skill_is_relative_to_the_base_rate():
    traces = []
    for i in range(20):
        traces += _trace(f"u{i}", "a", "11" if i % 2 else "10", gaps=(2.0,))
    cal = evaluate_calibration(traces)
    assert cal.base_rate == pytest.approx(0.5)
    assert cal.brier_reference == pytest.approx(0.25)
    for p in cal.predictors:
        assert p.brier_skill == pytest.approx(1 - p.brier / 0.25, abs=1e-3)
        assert sum(b.n for b in p.bins) == cal.n_predictions


def test_report_states_its_data_source():
    recs = [
        LearnerEvalRecord("t1", "treatment", 40, 70),
        LearnerEvalRecord("t2", "treatment", 50, 60),
        LearnerEvalRecord("c1", "control", 40, 50),
        LearnerEvalRecord("c2", "control", 50, 55),
    ]
    sim = evaluate_cohort_comparison(recs, [], [], data_source="simulated")
    assert "MÔ PHỎNG" in format_report_markdown(sim)
    assert "MÔ PHỎNG" not in format_report_markdown(evaluate_cohort_comparison(recs, [], []))
    with pytest.raises(ValueError):
        evaluate_cohort_comparison(recs, [], [], data_source="real-ish")


def test_due_policy_mirrors_the_app_queue():
    now = T0 + timedelta(days=5)
    states = {
        0: LearnerStateSnapshot(attempt_count=1, next_review_at=now + timedelta(days=3)),
        1: LearnerStateSnapshot(attempt_count=1, next_review_at=now - timedelta(days=1)),
        2: LearnerStateSnapshot(),
        3: LearnerStateSnapshot(attempt_count=1, next_review_at=now - timedelta(days=2)),
    }
    # overdue oldest first, then unseen, then soonest upcoming
    assert lexilingo_due_policy(0, 4, states, now) == [3, 1, 2, 0]
    assert fixed_cycle_policy(1, 3, states, now) == [3, 0, 1]


SMALL = SimConfig(n_per_group=30, seed=7)


def test_simulation_is_deterministic_with_equal_review_budget():
    a, b = run_simulation(SMALL), run_simulation(SMALL)
    assert a.report.to_dict() == b.report.to_dict()
    expected = SMALL.n_per_group * SMALL.study_days * SMALL.reviews_per_day
    assert a.reviews_treatment == a.reviews_control == expected
    assert a.report.data_source == "simulated"
    # identical learners in both arms, so the pre-test is identical too
    assert a.report.treatment.pre_mean == a.report.control.pre_mean


def test_aa_simulation_finds_no_difference():
    """Same policy in both arms: a pipeline that reports an effect here is biased."""
    for seed in (1, 2, 3):
        r = run_simulation(SimConfig(n_per_group=30, seed=seed), treatment_policy="fixed_cycle").report
        assert r.delta_hake_g_ci95_low <= 0.0 <= r.delta_hake_g_ci95_high, seed


def test_observed_summary_counts_learners_and_concepts():
    traces = _trace("u1", "a", "011") + _trace("u2", "b", "10")
    obs = summarize_observed(traces, since="2026-10-01", excluded=1)
    assert (obs.n_events, obs.n_learners, obs.n_concepts) == (5, 2, 2)
    assert obs.calibration.n_predictions == 3


@pytest.mark.asyncio
async def test_seed_learning_eval_exams_idempotent():
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.content import GrammarItem, QuestionItem, TestExam

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(GrammarItem.__table__.create)
        await conn.run_sync(QuestionItem.__table__.create)
        await conn.run_sync(TestExam.__table__.create)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        first = await seed_learning_eval_exams(session)
        assert first["inserted_questions"] == 60
        assert first["created_exams"] == 2
        assert first["pre_question_count"] == 30
        assert first["post_question_count"] == 30

        # Second run is idempotent (inserts 0 duplicates)
        second = await seed_learning_eval_exams(session)
        assert second["inserted_questions"] == 0
        assert second["created_exams"] == 0

        exams = (await session.execute(select(TestExam))).scalars().all()
        titles = {e.title: e for e in exams}
        assert PRE_TEST_TITLE in titles
        assert POST_TEST_TITLE in titles
        assert len(titles[PRE_TEST_TITLE].question_ids) == 30
        assert len(titles[POST_TEST_TITLE].question_ids) == 30
        assert set(titles[PRE_TEST_TITLE].question_ids).isdisjoint(
            set(titles[POST_TEST_TITLE].question_ids)
        )
        # Held out: no paper published, no item in a live pool.
        assert not any(e.is_published for e in exams)
        questions = (await session.execute(select(QuestionItem))).scalars().all()
        assert questions and not any(q.is_active for q in questions)
    await engine.dispose()


@pytest.mark.asyncio
async def test_seed_withdraws_items_an_older_seed_left_live():
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.content import GrammarItem, QuestionItem, TestExam

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(GrammarItem.__table__.create)
        await conn.run_sync(QuestionItem.__table__.create)
        await conn.run_sync(TestExam.__table__.create)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        await seed_learning_eval_exams(session)
        for q in (await session.execute(select(QuestionItem))).scalars():
            q.is_active = True
        for e in (await session.execute(select(TestExam))).scalars():
            e.is_published = True
        session.add(QuestionItem(prompt="unrelated", question_type="mcq", options=["a", "b"], answer="a",
                                 difficulty_level="B1", tags=["grammar"], is_active=True))
        await session.commit()

        summary = await seed_learning_eval_exams(session)
        assert summary["withdrawn_from_live_pools"] == 62
        active = (await session.execute(select(QuestionItem).where(QuestionItem.is_active.is_(True)))).scalars().all()
        assert [q.prompt for q in active] == ["unrelated"]
    await engine.dispose()



def test_poisson_binomial_tail_matches_binomial():
    from app.services.learning_effectiveness_eval import poisson_binomial_upper_tail

    # Binomial(3, 0.5): P(X >= 2) = 4/8
    assert poisson_binomial_upper_tail([0.5, 0.5, 0.5], 2) == pytest.approx(0.5)
    assert poisson_binomial_upper_tail([0.9] * 4, 0) == pytest.approx(1.0)
    assert poisson_binomial_upper_tail([0.2, 0.7], 2) == pytest.approx(0.14)


def test_stability_scale_ignores_same_session_repeats_and_finds_slow_forgetting():
    from app.services.learning_effectiveness_eval import profile_stability_scale

    same_session = _trace("u0", "a", "1111", gaps=(0.001,))
    assert profile_stability_scale(same_session).n_reviews == 0

    # Everything recalled after a week: the curve is too pessimistic, k > 1.
    spaced = [t for i in range(10) for t in _trace(f"u{i}", "a", "111", gaps=(7.0, 14.0))]
    rep = profile_stability_scale(spaced)
    assert rep.n_reviews == 20 and rep.observed_correct == 20
    assert rep.expected_correct_k1 < 20
    assert rep.scale_ci95[0] > 1.0

    # Everything forgotten: k < 1.
    lapsed = [t for i in range(10) for t in _trace(f"u{i}", "a", "100", gaps=(7.0, 14.0))]
    assert profile_stability_scale(lapsed).best_scale < 1.0



def test_every_concept_has_a_typed_item_per_form():
    from app.services.learning_effectiveness_eval import PRODUCTION_ITEMS

    assert set(PRODUCTION_ITEMS) == {p.concept_id for p in ISOMORPHIC_CONCEPT_PAIRS}
    prompts = set()
    for pre, post in PRODUCTION_ITEMS.values():
        assert pre.prompt != post.prompt
        for item in (pre, post):
            assert "___" in item.prompt and item.accepted
            assert all(a.startswith(item.prefix) for a in item.accepted)
            if item.prefix:
                assert f"{item.prefix}___" in item.prompt
            prompts.add(item.prompt)
    assert len(prompts) == 30


@pytest.mark.parametrize(
    "response,expected",
    [
        ("deadline", True),
        ("Deadline.", True),
        ("  DEADLINE ", True),
        ("line", True),  # typed only the ending after the shown prefix
        ("date", False),
        ("", False),
        (None, False),
    ],
)
def test_grade_production_vocab(response, expected):
    from app.services.learning_effectiveness_eval import PRODUCTION_ITEMS, grade_production

    assert grade_production(PRODUCTION_ITEMS["vocab.work_deadline"][0], response) is expected


def test_grade_production_accepts_listed_variants_only():
    from app.services.learning_effectiveness_eval import PRODUCTION_ITEMS, grade_production

    item = PRODUCTION_ITEMS["grammar.present_perfect_vs_past"][1]
    assert grade_production(item, "has worked")
    assert grade_production(item, "has  been working")
    assert grade_production(item, "\u2019s worked")
    assert not grade_production(item, "worked")


def test_ancova_recovers_a_known_effect_and_ignores_pre_imbalance():
    from app.services.learning_effectiveness_eval import ancova_treatment_effect

    # post = 10 + 0.5 * pre + 8 * treat exactly; treatment starts higher, so the
    # raw post difference (18) overstates the effect and ANCOVA must say 8.
    pres_t, pres_c = [40, 50, 60, 70], [20, 30, 40, 50]
    recs = [LearnerEvalRecord(f"t{i}", "treatment", p, 10 + 0.5 * p + 8) for i, p in enumerate(pres_t)]
    recs += [LearnerEvalRecord(f"c{i}", "control", p, 10 + 0.5 * p) for i, p in enumerate(pres_c)]
    res = ancova_treatment_effect(recs, n_boot=200)
    assert res.adjusted_diff == pytest.approx(8.0)
    assert res.pre_slope == pytest.approx(0.5)
    assert res.ci95_low == pytest.approx(8.0) and res.ci95_high == pytest.approx(8.0)
    with pytest.raises(ValueError):
        ancova_treatment_effect(recs[:5])


def test_mixed_paper_is_more_precise_than_mcq_only():
    """Same learners and policies; the typed items must not widen the ANCOVA interval."""
    widths = {}
    for paper in ("mcq", "mixed"):
        r = run_simulation(SimConfig(n_per_group=60, seed=11, paper=paper)).report
        widths[paper] = r.ancova.ci95_high - r.ancova.ci95_low
    assert widths["mixed"] < widths["mcq"]


def _obs(day: float, source: str | None = "lesson_answer", outcome: str = "correct",
         fmt: str | None = None, concept: str = "grammar:a", user: str = "u1") -> ObservationTrace:
    return ObservationTrace(user, concept, outcome, 1.0, T0 + timedelta(days=day), fmt, source)


def test_awaiting_counts_concepts_whose_last_exposure_is_under_seven_days_old():
    traces = [_obs(0), _obs(5), _obs(0, concept="grammar:b"), _obs(5, concept="eval:x"), _obs(6, user="u2")]
    assert awaiting_delayed_review(traces, T0 + timedelta(days=10)) == 2
    assert awaiting_delayed_review(traces, T0 + timedelta(days=12)) == 1


def test_wilson_matches_hand_computed_value_and_empty_sample():
    low, high = wilson_interval(8, 10)
    assert (low, high) == pytest.approx((0.4902, 0.9433), abs=1e-3)
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_delayed_retention_gap_boundary_is_inclusive_at_seven_days():
    assert delayed_retention([_obs(0), _obs(7)]).n == 1
    assert delayed_retention([_obs(0), _obs(6.9)]).n == 0


def test_delayed_retention_counts_correct_and_reports_interval():
    traces = [
        _obs(0, user="u1"), _obs(8, user="u1"),
        _obs(0, user="u2"), _obs(8, user="u2", outcome="incorrect"),
        _obs(0, user="u3"), _obs(8, user="u3", source="exercise"),
    ]
    r = delayed_retention(traces)
    assert (r.n, r.correct, r.unknown, r.learners) == (2, 1, 0, 2)
    assert r.rate == pytest.approx(1 / 2)
    assert r.ci_low < r.rate < r.ci_high


def test_any_exposure_restarts_the_clock_even_a_self_graded_one():
    traces = [_obs(0), _obs(5, "vocab_review", fmt="self_grade"), _obs(10)]
    assert delayed_retention(traces).n == 0
    assert delayed_retention(traces[:1] + [_obs(8)]).n == 1


def test_first_observation_and_non_learning_concepts_never_count():
    assert delayed_retention([_obs(30)]).n == 0
    for concept in ("eval:grammar:a", "skill:speaking"):
        assert delayed_retention([_obs(0, concept=concept), _obs(9, concept=concept)]).n == 0


@pytest.mark.parametrize("source,fmt", [
    ("chat", None), ("game_lapse", None), ("game", None), ("exercise", None), ("vocab_review", "self_grade"),
    ("lesson_answer", "self_grade"), ("learning_eval_pre", None),
])
def test_one_sided_or_self_graded_sources_are_not_counted(source, fmt):
    r = delayed_retention([_obs(0), _obs(9, source, fmt=fmt)])
    assert (r.n, r.unknown) == (0, 0)


def test_unknown_source_is_reported_not_counted_and_empty_rate_is_none():
    r = delayed_retention([_obs(0), _obs(9, source=None)])
    assert (r.n, r.unknown, r.rate, r.ci_low, r.ci_high) == (0, 1, None, None, None)


def test_weekly_delayed_retention_buckets_by_monday_of_the_counted_review():
    # T0 is Sunday 2026-11-01; day 8 = Monday 2026-11-09, day 16 = Tuesday 2026-11-17.
    traces = [
        _obs(0, user="u1"), _obs(8, user="u1"),
        _obs(0, user="u2"), _obs(16, user="u2", outcome="incorrect"),
    ]
    weeks = weekly_delayed_retention(traces)
    assert [(w.isoformat(), r.n, r.correct) for w, r in weeks] == [
        ("2026-11-09", 1, 1), ("2026-11-16", 1, 0),
    ]


def test_since_limits_which_reviews_count_but_not_which_observation_sets_the_gap():
    traces = [_obs(0), _obs(10), _obs(20, outcome="incorrect")]
    since = T0 + timedelta(days=15)
    r = delayed_retention(traces, since=since)
    assert (r.n, r.correct) == (1, 0)
    assert [(w.isoformat(), x.n) for w, x in weekly_delayed_retention(traces, since=since)] == [("2026-11-16", 1)]
    assert delayed_retention([_obs(14), _obs(16)], since=since).n == 0


def test_since_keeps_the_real_gap_to_an_observation_before_the_window():
    since = T0 + timedelta(days=9)
    assert delayed_retention([_obs(0), _obs(10)], since=since).n == 1


def test_learners_counts_distinct_users_behind_n_overall_and_per_week():
    traces = [
        _obs(0, user="u1", concept="a"), _obs(8, user="u1", concept="a"),
        _obs(0, user="u1", concept="b"), _obs(8, user="u1", concept="b"),
        _obs(0, user="u2", concept="a"), _obs(8, user="u2", concept="a"),
        _obs(0, user="u3", concept="a", source=None), _obs(8, user="u3", concept="a", source=None),
    ]
    r = delayed_retention(traces)
    assert (r.n, r.learners, r.unknown) == (3, 2, 1)
    assert [(x.n, x.learners) for _, x in weekly_delayed_retention(traces)] == [(3, 2)]


def test_csv_and_json_replays_keep_the_question_format(tmp_path):
    import json

    from scripts.eval_learning_outcomes import load_csv_traces

    csv_file = tmp_path / "obs.csv"
    csv_file.write_text(
        "uhash,is_test,concept_id,outcome,confidence,observed_at,question_format,source\n"
        "u,false,vocab:apple,correct,0.6,2026-12-01T00:00:00+00:00,self_grade,vocab_review\n"
        "u,false,vocab:pear,correct,1.0,2026-12-01T00:00:00+00:00,,lesson_answer\n",
        encoding="utf-8",
    )
    traces, _ = load_csv_traces(csv_file)

    assert [t.question_format for t in traces] == ["self_grade", None]
