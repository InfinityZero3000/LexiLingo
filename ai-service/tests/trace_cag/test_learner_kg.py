"""Learner knowledge graph: prerequisite readiness, rerank flag and the turn-metric numbers."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

import pytest

import api.services.trace_cag.retrieve as retrieve_mod
from api.clients.learner_state_client import LearnerStateResult, read_learner_state
from api.models.v3_schemas import RetrievalBundleV3, VectorHit
from api.services.trace_cag import nodes_v2, turn_metrics
from api.services.trace_cag.generate import _personalization_hint

NEW_FIELDS = {
    "learner_states_found": int,
    "learner_states_late": int,
    "struggling_hint": bool,
    "chat_error_concepts": int,
    "overlay_reordered": bool,
    "prereq_known": int,
    "prereq_min_readiness": (float, type(None)),
    "reference_chars": int,
    "prereq_reason": (str, type(None)),
    "prereq_ms": (float, type(None)),
    "learner_state_reason": (str, type(None)),
    "learner_state_late_reason": (str, type(None)),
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


async def _retrieve(
    monkeypatch: pytest.MonkeyPatch, *, query_nodes: list[dict[str, Any]] | None = None,
    vector_hits: list[VectorHit] | None = None, learner_reader: Any = None,
    mode: str = "read", **state: Any,
) -> dict[str, Any]:
    kg = _KGService()
    kg.query_concepts = MagicMock(return_value=query_nodes or [])
    monkeypatch.setattr("api.services.kg_service_v3.get_kg_service", lambda: kg)
    retrieval = _RetrievalV3()
    retrieval.retrieve = AsyncMock(return_value=RetrievalBundleV3(
        query="grammar", vector_hits=vector_hits or [], routed_topics=[],
    ))
    monkeypatch.setattr(retrieve_mod, "_get_retrieval_v3", AsyncMock(return_value=retrieval))
    monkeypatch.setattr(retrieve_mod, "_kg_cache_get", lambda key: None)
    monkeypatch.setattr(retrieve_mod, "_kg_cache_set", lambda key, data: None)
    monkeypatch.setattr(retrieve_mod.settings, "LEARNER_STATE_MODE", mode)
    monkeypatch.setattr(retrieve_mod.settings, "KG_ENABLED", True)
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
    with patch("api.clients.learner_state_client.read_learner_state", autospec=True,
               return_value=LearnerStateResult(), side_effect=learner_reader):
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
        "concept:grammar.past": {
            "mastery_probability": 0.3, "attempt_count": 4, "error_count": 3, "note": "SECRET",
            "last_interacted_at": datetime.now(UTC).isoformat(),
        },
        "concept:grammar.present": {"mastery_probability": 0.9},
    },
    "prerequisite_readiness": {"concept:grammar.past": 0.45, "concept:grammar.x": 0.8},
    "prereq_reason": "timeout",
    "prereq_ms": 12.5,
    "overlay_reordered": True,
    "learner_states_late": 1,
    "learner_state_reason": "deadline_exceeded",
    "learner_state_late_reason": "circuit_open",
}


def test_every_new_metric_is_present_with_a_scalar_type():
    doc = turn_metrics.build_turn_metrics(STATE)

    for key, expected in NEW_FIELDS.items():
        assert key in doc and isinstance(doc[key], expected), key
    assert doc["learner_states_found"] == 2
    assert doc["learner_states_late"] == 1
    assert doc["struggling_hint"] is True
    assert doc["overlay_reordered"] is True
    assert doc["prereq_known"] == 2
    assert doc["prereq_min_readiness"] == pytest.approx(0.45)
    assert doc["reference_chars"] == len("SECRET reference passage")


def test_an_empty_turn_reports_zeroes_not_missing_keys():
    doc = turn_metrics.build_turn_metrics({})

    assert (doc["learner_states_found"], doc["prereq_known"], doc["reference_chars"]) == (0, 0, 0)
    assert doc["struggling_hint"] is False and doc["overlay_reordered"] is False
    assert doc["learner_states_late"] == 0
    assert doc["prereq_min_readiness"] is None


def test_no_new_metric_holds_free_text():
    doc = turn_metrics.build_turn_metrics(STATE)

    assert "SECRET" not in repr({key: doc[key] for key in NEW_FIELDS})
    assert {type(doc[key]) for key in NEW_FIELDS} <= {int, float, bool, str, type(None)}
    assert doc["prereq_reason"] in {None, "timeout", "error"}
    assert doc["learner_state_reason"] == "deadline_exceeded"


@pytest.mark.parametrize(
    ("reason", "stored"),
    [("http_503", "http_503"), ("circuit_open", "circuit_open"), ("unexpected_error", "unexpected_error"),
     ("SECRET learner text", None), ("secret_learner_text", None), ("Deadline_exceeded", None),
     ("http_503\n", None), ("http_5034", None), (["deadline_exceeded"], None), (None, None)],
)
@pytest.mark.parametrize("field", ["learner_state_reason", "learner_state_late_reason"])
def test_a_learner_state_reason_is_stored_only_as_a_known_code(field, reason, stored):
    assert turn_metrics.build_turn_metrics({**STATE, field: reason})[field] == stored


def test_every_reason_the_learner_state_client_writes_is_a_known_code():
    import ast
    import inspect

    from api.clients import learner_state_client

    literals = {
        node.args[0].value
        for node in ast.walk(ast.parse(inspect.getsource(learner_state_client)))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "_degraded"
        and node.args and isinstance(node.args[0], ast.Constant)
    }
    assert literals and literals <= learner_state_client.DEGRADED_REASONS


def test_the_struggling_flag_is_the_decision_the_prompt_makes():
    now = datetime.now(UTC)
    fresh = {"count_14d": 2, "last_error_at": (now - timedelta(days=1)).isoformat()}
    expired = {"count_14d": 2, "last_error_at": (now - timedelta(days=15)).isoformat()}
    root = "concept:grammar.past"
    stale_practice = {**STATE["learner_concept_states"][root], "last_interacted_at": (now - timedelta(days=20)).isoformat()}
    for states, chat, expected in [
        (STATE["learner_concept_states"], {}, True),
        ({root: {"mastery_probability": 0.9, "attempt_count": 9}}, {}, False),
        ({root: stale_practice}, {}, False),
        ({}, {}, False),
        ({}, {root: fresh}, True),
        ({}, {root: expired}, False),
    ]:
        state = {**STATE, "learner_concept_states": states, "learner_chat_errors": chat, "learner_profile": {}}
        assert turn_metrics.build_turn_metrics(state)["struggling_hint"] is expected
        assert ("in recent conversations or practice" in _personalization_hint(state)) is expected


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


@pytest.fixture
def ranked_overlay() -> Iterator[list[dict[str, Any]]]:
    ranked: list[dict[str, Any]] = []
    original = retrieve_mod.rank_with_learner_overlay

    def capture(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        result = original(*args, **kwargs)
        ranked.extend(result)
        return result

    with patch.object(retrieve_mod, "rank_with_learner_overlay", autospec=True, side_effect=capture):
        yield ranked


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["top_k", "vector"])
async def test_late_read_loads_unseen_retrieval_concepts(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]], source: str,
) -> None:
    concept_id = "concept:grammar.late"
    persisted = {
        "mastery_probability": 0.2, "attempt_count": 4, "error_count": 2,
        "last_interacted_at": datetime.now(UTC) - timedelta(days=7),
    }
    existing = {"concept:grammar.first": {"mastery_probability": 0.7}}
    original = {key: dict(value) for key, value in existing.items()}
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult(states={concept_id: persisted}))
    kwargs = (
        {"query_nodes": [{"id": concept_id, "title": "Late concept", "score": 0.8}]}
        if source == "top_k" else
        {"vector_hits": [VectorHit(id=concept_id, score=0.8, snippet="Late concept")]}
    )

    result = await _retrieve(monkeypatch, learner_reader=reader, learner_concept_states=existing, **kwargs)

    reader.assert_awaited_once()
    assert reader.await_args.args[0] == "u"
    assert concept_id in reader.await_args.args[1]
    assert "concept:grammar.first" not in reader.await_args.args[1]
    late = next(item for item in ranked_overlay if item["concept_id"] == concept_id)
    assert late["learner_state_source"] == "persisted"
    assert late["learner_mastery"] == 0.2
    assert late["recent_error_signal"] == pytest.approx(0.25, abs=1e-5)
    assert result["learner_states_late"] == 1
    assert "learner_concept_states" not in result
    assert existing == original
    assert turn_metrics.build_turn_metrics(result)["learner_states_late"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reader_kwargs", "reason"),
    [
        ({"return_value": LearnerStateResult(degraded=True, reason="deadline_exceeded")}, "deadline_exceeded"),
        ({"side_effect": RuntimeError("boom")}, "unexpected_error"),
        ({"return_value": LearnerStateResult(states={})}, None),
    ],
)
async def test_a_degraded_late_read_leaves_its_reason_in_the_turn_row(
    monkeypatch: pytest.MonkeyPatch, reader_kwargs: dict[str, Any], reason: str | None,
) -> None:
    reader = create_autospec(read_learner_state, **reader_kwargs)
    result = await _retrieve(
        monkeypatch, learner_reader=reader, learner_concept_states={},
        query_nodes=[{"id": "concept:grammar.late", "title": "Late concept", "score": 0.8}],
    )

    reader.assert_awaited_once()
    assert result["learner_state_late_reason"] == reason
    assert turn_metrics.build_turn_metrics(result)["learner_state_late_reason"] == reason


@pytest.mark.asyncio
async def test_card_lookup_sees_late_read_states_without_writing_them(monkeypatch: pytest.MonkeyPatch) -> None:
    from api.services.trace_cag import concept_cards

    concept_id = "concept:grammar.late"
    persisted = {"mastery_probability": 0.9, "attempt_count": 9}
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult(states={concept_id: persisted}))
    monkeypatch.setattr(retrieve_mod.settings, "TRACECAG_CONCEPT_CARD_MODE", "shadow")

    with patch.object(concept_cards, "lookup_for_state", autospec=True, return_value=None) as lookup:
        result = await _retrieve(
            monkeypatch, learner_reader=reader,
            learner_concept_states={"concept:grammar.first": {"mastery_probability": 0.7}},
            query_nodes=[{"id": concept_id, "title": "Late concept", "score": 0.8}],
        )

    seen = lookup.await_args.args[0]["learner_concept_states"]
    assert seen[concept_id] == persisted
    assert seen["concept:grammar.first"] == {"mastery_probability": 0.7}
    assert "learner_concept_states" not in result


@pytest.mark.asyncio
async def test_late_read_merges_chat_errors_into_the_signal_without_writing_state(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
) -> None:
    concept_id = "concept:grammar.late"
    chat = {concept_id: {"count_14d": 3, "last_error_at": datetime.now(UTC)}}
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult(chat_errors=chat))

    result = await _retrieve(
        monkeypatch, learner_reader=reader,
        query_nodes=[{"id": concept_id, "title": "Late concept", "score": 0.8}],
    )

    late = next(item for item in ranked_overlay if item["concept_id"] == concept_id)
    assert late["recent_error_signal"] == pytest.approx(1.0, abs=1e-3)
    assert late["learner_state_source"] == "prior"
    assert "learner_chat_errors" not in result and "learner_concept_states" not in result


@pytest.mark.asyncio
async def test_overlay_load_puts_chat_errors_in_state(monkeypatch):
    _kg(monkeypatch)
    chat = {"concept:grammar.past": {"count_14d": 2, "last_error_at": "2026-12-09T00:00:00+00:00"}}
    client = MagicMock()
    client.batch_get = AsyncMock(return_value=LearnerStateResult(state_epoch=1, chat_errors=chat))
    monkeypatch.setattr(nodes_v2.settings, "LEARNER_STATE_MODE", "read")
    monkeypatch.setattr(nodes_v2.settings, "LEARNER_STATE_DEADLINE_MS", 40)
    monkeypatch.setattr(nodes_v2.settings, "KG_ENABLED", True)
    monkeypatch.setattr("api.clients.learner_state_client.get_learner_state_client", lambda: client)

    result = await nodes_v2._load_learner_concept_overlay(
        {"user_id": "u"}, {"diagnosis_root_causes": ["concept:grammar.past"]}
    )

    assert result["learner_chat_errors"] == chat


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["raising", "degraded"])
async def test_late_read_failure_keeps_ranking_with_prior(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture, failure: str,
) -> None:
    reader = create_autospec(read_learner_state)
    if failure == "raising":
        reader.side_effect = RuntimeError("backend unavailable")
    else:
        reader.return_value = LearnerStateResult(
            degraded=True, reason="timeout", states={"concept:grammar.first": {"mastery_probability": 0.1}},
        )

    result = await _retrieve(
        monkeypatch, learner_reader=reader, learner_concept_states={},
        query_nodes=[{"id": "concept:grammar.late", "title": "Late concept"}],
    )

    reader.assert_awaited_once()
    assert ranked_overlay and all(item["learner_state_source"] == "prior" for item in ranked_overlay)
    assert result["retrieval_trace"] and result["learner_states_late"] == 0
    assert "Late learner-state overlay" in caplog.text


@pytest.mark.asyncio
async def test_late_read_requests_only_twenty_unique_missing_kg_ids(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
) -> None:
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())
    ids = ["error:bad", "ext_chunk", "benchmark_context", "vector_chunk", "concept:loaded"]
    ids += [f"concept:late{i}" for i in range(30)]
    nodes = [{"id": concept_id, "title": concept_id, "depth": 1} for concept_id in ids]
    monkeypatch.setenv("TRACECAG_KG_TOPK", "50")
    monkeypatch.setenv("TRACECAG_KG_CONTEXT_TOKEN_BUDGET", "10000")

    await _retrieve(
        monkeypatch, learner_reader=reader, query_nodes=nodes,
        learner_concept_states={"concept:loaded": {"mastery_probability": 0.9}},
        diagnosis_errors=[{"span": "bad", "correction": "good"}],
    )

    reader.assert_awaited_once()
    requested = reader.await_args.args[1]
    assert len(requested) == len(set(requested)) == 20
    assert all(concept_id.startswith("concept:late") for concept_id in requested)


@pytest.mark.asyncio
@pytest.mark.parametrize("preload_source", [
    "kg_expanded_nodes", "kg_seed_concepts", "diagnosis_root_causes", "prerequisite_readiness",
])
async def test_late_read_skips_sparse_preloaded_concepts(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]], preload_source: str,
) -> None:
    concept_id = "concept:grammar.preloaded"
    node = {"id": concept_id, "title": "Preloaded concept"}
    preload = {
        "kg_expanded_nodes": [node],
        "kg_seed_concepts": [concept_id],
        "diagnosis_root_causes": [concept_id],
        "prerequisite_readiness": {concept_id: 0.5},
    }
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())

    result = await _retrieve(
        monkeypatch, learner_reader=reader, query_nodes=[node],
        **{"kg_expanded_nodes": [], "learner_concept_states": {}, preload_source: preload[preload_source]},
    )

    reader.assert_not_awaited()
    assert result["learner_states_late"] == 0
    assert ranked_overlay and all(item["learner_state_source"] == "prior" for item in ranked_overlay)


@pytest.mark.asyncio
async def test_late_read_skips_exhausted_budget(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    for stage in ("KG", "VECTOR", "FUSION"):
        monkeypatch.setenv(f"TRACECAG_RETRIEVE_BUDGET_{stage}_MS", "0")
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())

    result = await _retrieve(
        monkeypatch, learner_reader=reader, kg_expanded_nodes=[],
        query_nodes=[{"id": "concept:grammar.late", "title": "Late concept"}],
    )

    reader.assert_not_awaited()
    assert result["learner_states_late"] == 0
    assert ranked_overlay and all(item["learner_state_source"] == "prior" for item in ranked_overlay)
    assert result["retrieval_trace"]
    assert "Late learner-state overlay" not in caplog.text


@pytest.mark.asyncio
async def test_non_kg_vector_ids_are_never_requested(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
) -> None:
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())
    hits = [VectorHit(id=concept_id, score=0.8, snippet=concept_id) for concept_id in ["error:bad", "ext_vector", "concept:vector"]]

    await _retrieve(monkeypatch, learner_reader=reader, vector_hits=hits, kg_expanded_nodes=[])

    reader.assert_awaited_once_with("u", ["concept:vector"])


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,user_id", [("off", "u"), ("shadow", "u"), ("read", None)])
async def test_late_read_respects_mode_and_user_guards(
    monkeypatch: pytest.MonkeyPatch, mode: str, user_id: str | None,
) -> None:
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())

    result = await _retrieve(monkeypatch, learner_reader=reader, mode=mode, user_id=user_id)

    reader.assert_not_awaited()
    assert result["learner_states_late"] == 0


@pytest.mark.asyncio
async def test_benchmark_candidates_skip_late_read(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = create_autospec(read_learner_state, return_value=LearnerStateResult())
    monkeypatch.setattr(retrieve_mod, "_build_benchmark_candidates", lambda state: ([{
        "item_id": "concept:benchmark", "title": "Benchmark", "text": "Evidence",
        "kg_depth": 1, "vec_sim": 0.8, "turns_ago": 0, "precomputed_score": 0.8,
    }], set()))

    result = await _retrieve(monkeypatch, learner_reader=reader)

    reader.assert_not_awaited()
    assert result["learner_states_late"] == 0


@pytest.mark.asyncio
async def test_current_turn_diagnosis_sets_recent_error_signal(
    monkeypatch: pytest.MonkeyPatch, ranked_overlay: list[dict[str, Any]],
) -> None:
    await _retrieve(monkeypatch, diagnosis_root_causes=["concept:grammar.first"])

    current = next(item for item in ranked_overlay if item["concept_id"] == "concept:grammar.first")
    other = next(item for item in ranked_overlay if item["concept_id"] == "concept:grammar.second")
    assert current["recent_error_signal"] == 1.0
    assert other["recent_error_signal"] == 0.0
