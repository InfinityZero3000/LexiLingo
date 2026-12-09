"""Learner knowledge graph: prerequisite readiness, rerank flag and the turn-metric numbers."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

import api.services.trace_cag.retrieve as retrieve_mod
from api.clients.learner_state_client import LearnerStateResult
from api.models.v3_schemas import RetrievalBundleV3
from api.services.trace_cag import nodes_v2, turn_metrics
from api.services.trace_cag.generate import _personalization_hint

NEW_FIELDS = {
    "learner_states_found": int,
    "struggling_hint": bool,
    "overlay_reordered": bool,
    "prereq_known": int,
    "prereq_min_readiness": (float, type(None)),
    "reference_chars": int,
    "prereq_reason": (str, type(None)),
    "prereq_ms": (float, type(None)),
}


def _kg(monkeypatch, prerequisites=None, error=None):
    def get_prerequisites(ids):
        if error:
            raise error
        return {k: v for k, v in (prerequisites or {}).items() if k in ids}

    kg = MagicMock()
    kg.get_prerequisites = MagicMock(side_effect=get_prerequisites)
    monkeypatch.setattr("api.services.kg_service_v3.get_kg_service", lambda: kg)
    return kg


def _client(monkeypatch, states):
    client = MagicMock()
    client.batch_get = AsyncMock(return_value=LearnerStateResult(state_epoch=1, states=states))
    monkeypatch.setattr(nodes_v2.settings, "LEARNER_STATE_MODE", "read")
    monkeypatch.setattr(nodes_v2.settings, "LEARNER_STATE_DEADLINE_MS", 40)
    monkeypatch.setattr(nodes_v2.settings, "KG_ENABLED", True)
    monkeypatch.setattr("api.clients.learner_state_client.get_learner_state_client", lambda: client)
    return client


@pytest.mark.asyncio
async def test_prerequisites_ride_the_one_batch_get_and_become_readiness(monkeypatch):
    _kg(monkeypatch, {"concept:grammar.past": ["concept:grammar.present", "concept:grammar.unseen"]})
    client = _client(monkeypatch, {"concept:grammar.present": {"mastery_probability": 0.2}})

    result = await nodes_v2._load_learner_concept_overlay(
        {"user_id": "u"},
        {
            "diagnosis_root_causes": ["concept:grammar.past"],
            "kg_seed_concepts": ["concept:s"],
            "kg_expanded_nodes": [{"id": "concept:e"}],
        },
    )

    assert client.batch_get.await_count == 1
    assert client.batch_get.await_args.args[1] == [
        "concept:grammar.past", "concept:s",
        "concept:grammar.present", "concept:grammar.unseen", "concept:e",
    ]
    assert result["prerequisite_readiness"] == {"concept:grammar.past": pytest.approx(0.2)}
    assert result["prereq_reason"] is None and result["prereq_ms"] >= 0.0


@pytest.mark.asyncio
async def test_an_unmeasured_prerequisite_leaves_readiness_unset(monkeypatch):
    _kg(monkeypatch, {"concept:a": ["concept:p"]})
    _client(monkeypatch, {})

    result = await nodes_v2._load_learner_concept_overlay({"user_id": "u"}, {"kg_seed_concepts": ["concept:a"]})

    assert result["prerequisite_readiness"] == {}


@pytest.mark.asyncio
async def test_prerequisites_never_push_roots_out_and_the_cap_still_holds(monkeypatch):
    many = {"concept:root": [f"concept:p{i}" for i in range(40)]}
    _kg(monkeypatch, many)
    client = _client(monkeypatch, {})

    await nodes_v2._load_learner_concept_overlay(
        {"user_id": "u"},
        {
            "diagnosis_root_causes": ["concept:root"],
            "kg_expanded_nodes": [{"id": f"concept:x{i}"} for i in range(80)],
        },
    )

    requested = client.batch_get.await_args.args[1]
    assert len(requested) == 60 and requested[0] == "concept:root"
    assert len([c for c in requested if c.startswith("concept:p")]) == nodes_v2._PREREQ_IDS


@pytest.mark.asyncio
async def test_only_the_first_few_concepts_are_looked_up(monkeypatch):
    kg = _kg(monkeypatch, {})
    _client(monkeypatch, {})

    await nodes_v2._load_learner_concept_overlay(
        {"user_id": "u"}, {"kg_expanded_nodes": [{"id": f"concept:{i}"} for i in range(30)]}
    )

    assert len(kg.get_prerequisites.call_args.args[0]) == nodes_v2._PREREQ_CONCEPTS


@pytest.mark.asyncio
async def test_a_kg_failure_costs_readiness_not_the_learner_state(monkeypatch):
    _kg(monkeypatch, error=RuntimeError("kuzu closed"))
    client = _client(monkeypatch, {"concept:a": {"mastery_probability": 0.3}})

    result = await nodes_v2._load_learner_concept_overlay({"user_id": "u"}, {"kg_seed_concepts": ["concept:a"]})

    assert result["prerequisite_readiness"] == {}
    assert result["prereq_reason"] == "error"
    assert result["learner_concept_states"] == {"concept:a": {"mastery_probability": 0.3}}
    assert client.batch_get.await_args.args[1] == ["concept:a"]


@pytest.mark.asyncio
async def test_kg_disabled_skips_the_lookup(monkeypatch):
    kg = _kg(monkeypatch, {"concept:a": ["concept:p"]})
    _client(monkeypatch, {})
    monkeypatch.setattr(nodes_v2.settings, "KG_ENABLED", False)

    result = await nodes_v2._load_learner_concept_overlay({"user_id": "u"}, {"kg_seed_concepts": ["concept:a"]})

    kg.get_prerequisites.assert_not_called()
    assert result["prereq_reason"] is None


class _KGService:
    def query_concepts(self, query, learner_level="B1", top_k=8):
        return []


class _RetrievalV3:
    async def retrieve(self, user_input, seed_nodes, ctx):
        return RetrievalBundleV3(query=user_input, vector_hits=[], routed_topics=[])


async def _retrieve(monkeypatch, **state):
    monkeypatch.setattr("api.services.kg_service_v3.get_kg_service", lambda: _KGService())
    monkeypatch.setattr(retrieve_mod, "_get_retrieval_v3", AsyncMock(return_value=_RetrievalV3()))
    monkeypatch.setattr(retrieve_mod, "_kg_cache_get", lambda key: None)
    monkeypatch.setattr(retrieve_mod, "_kg_cache_set", lambda key, data: None)
    monkeypatch.setattr(retrieve_mod.settings, "LEARNER_STATE_MODE", "read")
    nodes = [
        {"id": "concept:grammar.first", "title": "First", "relation": "related_to", "keywords": "k", "depth": 1},
        {"id": "concept:grammar.second", "title": "Second", "relation": "related_to", "keywords": "k", "depth": 1},
        {"id": "ext_chunk", "title": "Third", "relation": "related_to", "keywords": "k", "depth": 1},
    ]
    base = {
        "user_input": "tell me about grammar", "session_id": "s", "user_id": "u",
        "retrieval_policy": "rapid", "learner_profile": {"level": "B1"}, "conversation_history": [],
        "diagnosis_root_causes": [], "diagnosis_confidence": 0.9, "diagnosis_errors": [],
        "kg_seed_concepts": [], "kg_expanded_nodes": nodes,
    }
    return await retrieve_mod.retrieve_node({**base, **state})


@pytest.mark.asyncio
async def test_rerank_flag_is_false_when_the_overlay_changes_nothing(monkeypatch):
    result = await _retrieve(monkeypatch, learner_concept_states={})
    assert result["overlay_reordered"] is False


@pytest.mark.asyncio
async def test_rerank_flag_turns_on_when_learner_state_reorders_the_prompt(monkeypatch):
    baseline = await _retrieve(monkeypatch, learner_concept_states={})
    order = [item["item_id"] for item in baseline["retrieval_trace"]]
    states = {order[0]: {"mastery_probability": 1.0}, order[-1]: {"mastery_probability": 0.0}}

    result = await _retrieve(monkeypatch, learner_concept_states=states)

    assert result["overlay_reordered"] is True
    assert [item["item_id"] for item in result["retrieval_trace"]] != order


@pytest.mark.asyncio
async def test_readiness_demotes_a_concept_and_ignores_ids_that_are_not_concepts(monkeypatch):
    baseline = await _retrieve(monkeypatch, learner_concept_states={})
    order = [item["item_id"] for item in baseline["retrieval_trace"]]

    result = await _retrieve(
        monkeypatch,
        learner_concept_states={},
        prerequisite_readiness={order[0]: 0.0, "ext_chunk": 1.0, "no-such-item": 0.0},
    )

    new_order = [item["item_id"] for item in result["retrieval_trace"]]
    assert new_order[-1] == order[0] and result["overlay_reordered"] is True


STATE = {
    "user_input": "SECRET learner text",
    "tutor_response": "SECRET reply",
    "retrieved_context": "SECRET reference passage",
    "diagnosis_root_causes": ["concept:grammar.past"],
    "learner_concept_states": {
        "concept:grammar.past": {"mastery_probability": 0.3, "error_count": 3, "note": "SECRET"},
        "concept:grammar.present": {"mastery_probability": 0.9},
    },
    "prerequisite_readiness": {"concept:grammar.past": 0.45, "concept:grammar.x": 0.8},
    "prereq_reason": "timeout",
    "prereq_ms": 12.5,
    "overlay_reordered": True,
}


def test_every_new_metric_is_present_with_a_scalar_type():
    doc = turn_metrics.build_turn_metrics(STATE)

    for key, expected in NEW_FIELDS.items():
        assert key in doc and isinstance(doc[key], expected), key
    assert doc["learner_states_found"] == 2
    assert doc["struggling_hint"] is True
    assert doc["overlay_reordered"] is True
    assert doc["prereq_known"] == 2
    assert doc["prereq_min_readiness"] == pytest.approx(0.45)
    assert doc["reference_chars"] == len("SECRET reference passage")


def test_an_empty_turn_reports_zeroes_not_missing_keys():
    doc = turn_metrics.build_turn_metrics({})

    assert (doc["learner_states_found"], doc["prereq_known"], doc["reference_chars"]) == (0, 0, 0)
    assert doc["struggling_hint"] is False and doc["overlay_reordered"] is False
    assert doc["prereq_min_readiness"] is None


def test_no_new_metric_holds_free_text():
    doc = turn_metrics.build_turn_metrics(STATE)

    assert "SECRET" not in repr({key: doc[key] for key in NEW_FIELDS})
    assert {type(doc[key]) for key in NEW_FIELDS} <= {int, float, bool, str, type(None)}
    assert doc["prereq_reason"] in {None, "timeout", "error"}


def test_the_struggling_flag_is_the_decision_the_prompt_makes():
    for states, expected in [
        (STATE["learner_concept_states"], True),
        ({"concept:grammar.past": {"mastery_probability": 0.9, "error_count": 5}}, False),
        ({}, False),
    ]:
        state = {**STATE, "learner_concept_states": states, "learner_profile": {}}
        assert turn_metrics.build_turn_metrics(state)["struggling_hint"] is expected
        assert ("persistent track record" in _personalization_hint(state)) is expected


def test_the_kg_builds_its_prerequisite_index_from_the_edges_once():
    from api.services.kg_service_v3 import KnowledgeGraphServiceV3

    rows = [["concept:b", "concept:a"], ["concept:b", "concept:z"], ["concept:c", "concept:b"]]

    class _Result:
        def has_next(self):
            return bool(rows)

        def get_next(self):
            return rows.pop(0)

    conn = MagicMock()
    conn.execute.return_value = _Result()
    service = object.__new__(KnowledgeGraphServiceV3)
    service._conn = conn
    service._concepts_cache = {}
    service._prerequisites = {}

    service._build_prerequisites()
    first = service.get_prerequisites(["concept:b", "concept:c", "concept:none"])
    first["concept:b"].append("mutated")

    assert first["concept:c"] == ["concept:b"]
    assert service.get_prerequisites(["concept:b"]) == {"concept:b": ["concept:a", "concept:z"]}
    assert "prerequisite_of" in conn.execute.call_args.args[0]
    conn.execute.assert_called_once()
