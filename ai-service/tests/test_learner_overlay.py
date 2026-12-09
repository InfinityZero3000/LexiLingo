from datetime import UTC, datetime, timedelta

import pytest

from api.services.learner_overlay import forgetting_risk, prerequisite_readiness, rank_with_learner_overlay


NOW = datetime(2026, 7, 13, tzinfo=UTC)


def test_two_users_can_rank_same_shared_candidates_differently():
    candidates = [
        {"concept_id": "a", "relevance": 0.8},
        {"concept_id": "b", "relevance": 0.8},
    ]
    user_a = {"a": {"mastery_probability": 0.95}, "b": {"mastery_probability": 0.1}}
    user_b = {"a": {"mastery_probability": 0.1}, "b": {"mastery_probability": 0.95}}

    assert rank_with_learner_overlay(candidates, user_a, now=NOW)[0]["concept_id"] == "b"
    assert rank_with_learner_overlay(candidates, user_b, now=NOW)[0]["concept_id"] == "a"


def test_missing_state_uses_prior_without_mutating_input_and_caps_top_k():
    candidates = [{"concept_id": str(i), "relevance": 0.5} for i in range(10)]
    original = [dict(item) for item in candidates]

    ranked = rank_with_learner_overlay(candidates, {}, now=NOW, top_k=3)

    assert len(ranked) == 3
    assert candidates == original
    assert all(item["learner_state_source"] == "prior" for item in ranked)


def test_forgetting_risk_increases_for_stale_state():
    candidates = [{"concept_id": "fresh", "relevance": 0.5}, {"concept_id": "stale", "relevance": 0.5}]
    states = {
        "fresh": {"mastery_probability": 0.5, "stability_days": 3, "last_interacted_at": NOW},
        "stale": {
            "mastery_probability": 0.5,
            "stability_days": 3,
            "last_interacted_at": NOW - timedelta(days=30),
        },
    }

    ranked = rank_with_learner_overlay(candidates, states, now=NOW)

    assert ranked[0]["concept_id"] == "stale"
    assert ranked[0]["forgetting_risk"] > ranked[1]["forgetting_risk"]


def test_equal_scores_preserve_input_order_stably():
    candidates = [
        {"concept_id": "z", "relevance": 0.5},
        {"concept_id": "a", "relevance": 0.5},
        {"concept_id": "m", "relevance": 0.5},
    ]

    ranked = rank_with_learner_overlay(candidates, {}, now=NOW)

    assert [item["concept_id"] for item in ranked] == ["z", "a", "m"]


def test_malformed_state_values_and_timestamps_fall_back_safely():
    candidates = [{"concept_id": "a", "relevance": "invalid"}]
    states = {
        "a": {
            "mastery_probability": "invalid",
            "stability_days": "invalid",
            "last_interacted_at": "not-a-timestamp",
        }
    }

    ranked = rank_with_learner_overlay(candidates, states, now=NOW)

    assert len(ranked) == 1
    assert ranked[0]["learner_mastery"] == 0.5
    assert ranked[0]["forgetting_risk"] == 0.0
    assert isinstance(ranked[0]["learner_score"], float)


def test_overlay_does_not_mutate_candidates_or_learner_states():
    candidates = [{"concept_id": "a", "metadata": {"shared": True}}]
    states = {
        "a": {
            "mastery_probability": 0.4,
            "last_interacted_at": NOW.isoformat(),
            "metadata": {"source": "test"},
        }
    }
    candidates_before = [{**candidates[0], "metadata": dict(candidates[0]["metadata"])}]
    states_before = {"a": {**states["a"], "metadata": dict(states["a"]["metadata"])}}

    ranked = rank_with_learner_overlay(candidates, states, now=NOW)
    ranked[0]["metadata"]["shared"] = False

    assert candidates == candidates_before
    assert states == states_before


@pytest.mark.parametrize(
    ("elapsed", "stability", "expected"),
    [
        (0.0, 3.0, 0.0),
        (3.0, 3.0, 0.1),
        (30.0, 3.0, 0.453289),
        (1.0, 0.25, 0.281722),
        (365.0, 3650.0, 0.011526),
        (1.0, 0.0, 0.281722),
    ],
)
def test_forgetting_risk_is_one_minus_the_backend_power_law(elapsed, stability, expected):
    # expected = 1 - (1 + 19/81 * t / S) ** -0.5 from backend learner_state._retrievability, S floored at 0.25
    assert forgetting_risk(elapsed, stability) == pytest.approx(expected, abs=1e-6)


def test_stability_means_ninety_percent_recall_at_t_equals_s():
    assert forgetting_risk(7.0, 7.0) == pytest.approx(0.1)


def test_unready_prerequisites_demote_a_concept_and_unmeasured_ones_do_not():
    candidates = [
        {"concept_id": "advanced", "relevance": 0.6, "prerequisite_readiness": 0.0},
        {"concept_id": "basic", "relevance": 0.5},
    ]
    assert rank_with_learner_overlay(candidates, {}, now=NOW)[0]["concept_id"] == "basic"
    candidates[0].pop("prerequisite_readiness")
    assert rank_with_learner_overlay(candidates, {}, now=NOW)[0]["concept_id"] == "advanced"


def test_readiness_is_mean_mastery_of_measured_prerequisites_only():
    states = {"p1": {"mastery_probability": 0.2}, "p2": {"mastery_probability": 0.6}, "p4": {"mastery_probability": None}}
    prerequisites = {"c1": ["p1", "p2", "p3"], "c2": ["p3"], "c3": ["p4"], "c4": []}

    assert prerequisite_readiness(prerequisites, states) == {"c1": pytest.approx(0.4)}
