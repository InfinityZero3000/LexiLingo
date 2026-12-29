"""Concept-card L1: keys, bands, bounded lookup, shadow safety and the serving gate."""
from __future__ import annotations

import asyncio
from unittest import mock

import pytest

import api.services.trace_cag.concept_cards as cards
import api.services.trace_cag.retrieve as retrieve_mod
from api.core.config import settings
from api.services.kg_service_v3 import KnowledgeGraphServiceV3
from api.services.trace_cag.turn_metrics import build_turn_metrics

BASE = ("concept:grammar.past_simple", "B1", "vi", "new", "kg_v1", "card-v1")


def _doc(status: str, **extra) -> dict:
    return {"_id": "x", "status": status, "body": "Past simple is for finished actions.", "quiz": {"q": "Q?", "answer": "A"}, **extra}


@pytest.fixture(autouse=True)
def _clean():
    # The mapper keeps a description matrix and reads the retrieval singleton; another test file may leave both set.
    saved = retrieve_mod._retrieval_v3_instance
    retrieve_mod._retrieval_v3_instance = None
    cards.clear_cache()
    cards.reset_question_cache()
    yield
    cards.clear_cache()
    cards.reset_question_cache()
    retrieve_mod._retrieval_v3_instance = saved


def test_key_changes_with_every_part():
    base = cards.card_key(*BASE)
    for i, other in enumerate(["concept:x", "A2", "en", "mastered", "kg_v2", "card-v2"]):
        parts = list(BASE)
        parts[i] = other
        assert cards.card_key(*parts) != base
    assert cards.card_key(*BASE) == base


def test_bands_and_lang():
    assert cards.mastery_band(None) == "new"
    assert cards.mastery_band({"mastery_probability": None}) == "new"
    assert cards.mastery_band({"mastery_probability": 0.39}) == "new"
    assert cards.mastery_band({"mastery_probability": 0.40}) == "developing"
    assert cards.mastery_band({"mastery_probability": 0.70}) == "mastered"
    assert cards.card_lang("Vietnamese") == "vi" and cards.card_lang("vi") == "vi"
    assert cards.card_lang("French") == "en" and cards.card_lang(None) == "en"


def test_pick_concept_is_closed_and_reports_its_source():
    a, b = "concept:grammar.past_simple", "concept:grammar.passive_voice"
    qa = "concept:grammar.to-go-to-buy-or-to-go-buy-575dcc05a3"
    assert cards.pick_concept_with_source({"diagnosis_root_causes": [a], "kg_seed_concepts": [b]}) == (a, "root_cause")
    assert cards.pick_concept_with_source({"diagnosis_root_causes": [qa, a], "kg_seed_concepts": [b]}) == (a, "root_cause")
    assert cards.pick_concept_with_source({"diagnosis_root_causes": [qa], "kg_seed_concepts": [qa, b]}) == (b, "seed")
    assert cards.pick_concept_with_source({"kg_seed_concepts": [qa]}) == ("", "none")
    assert cards.pick_concept({}) == ""
    from api.services.trace_cag.nodes_v2 import DIAGNOSIS_LABELS

    assert cards.card_concepts() == {v for v in DIAGNOSIS_LABELS.values() if v} and len(cards.card_concepts()) == 20


@pytest.mark.asyncio
async def test_only_approved_is_a_hit_but_any_status_is_measured():
    for status, hit in [("approved", True), ("draft", False), ("verified", False), ("rejected", False)]:
        cards.clear_cache()
        with mock.patch.object(cards, "_fetch", autospec=True, return_value=_doc(status)):
            res = await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
        assert res.hit is hit and res.would_hit_any_status is True
        assert (res.card is not None) is hit


@pytest.mark.asyncio
async def test_missing_card_error_and_timeout_are_misses_and_never_raise(monkeypatch):
    with mock.patch.object(cards, "_fetch", autospec=True, return_value=None):
        assert (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")).reason == "no_card"
    cards.clear_cache()
    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=RuntimeError("mongo down")):
        res = await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
    assert not res.hit and res.reason == "error"

    async def slow(key: str):
        await asyncio.sleep(1)

    monkeypatch.setattr(cards, "LOOKUP_TIMEOUT_S", 0.01)
    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=slow):
        res = await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
    assert not res.hit and res.reason == "timeout"


@pytest.mark.asyncio
async def test_errors_are_not_cached_and_hits_are_():
    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=RuntimeError("x")) as f:
        await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
    assert len(cards._cache) == 0
    with mock.patch.object(cards, "_fetch", autospec=True, return_value=_doc("approved")) as f:
        await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
        await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
    assert f.call_count == 1


@pytest.mark.asyncio
async def test_card_does_not_survive_a_kg_or_policy_change():
    stored = {cards.card_key("c:a", "B1", "vi", "new", "kg_v1", "card-v1"): _doc("approved")}

    async def fetch(key: str):
        return stored.get(key)

    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=fetch):
        assert (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")).hit
        assert not (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v2")).hit
        assert not (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1", "card-v2")).hit


def test_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(cards, "CACHE_MAX_ENTRIES", 3)
    for i in range(10):
        cards._cache_put(str(i), None)
    assert len(cards._cache) == 3


def test_render_keeps_the_card_plus_at_most_three_internal_evidence_items():
    out = cards.render_card_context(
        {"concept_id": "c:a", "band": "new", "body": "BODY", "quiz": {"q": "Q?"}},
        [{"text": "e1"}, {"text": "ext", "is_external": True}, {"text": "e2"}, {"text": "e3"}, {"text": "e4"}],
    )
    assert "BODY" in out and "e1" in out and "e2" in out and "e3" in out and "e4" not in out and "ext" not in out
    full = cards.render_card_context(
        {"concept_id": "c:a", "band": "new", "body": "B", "rule": "R", "vi_note": "VN", "common_errors": ["x", "y"]}, [])
    assert "Rule: R" in full and "VN" in full and "Common errors: x; y" in full


def test_dependencies_name_kg_and_policy():
    assert cards.card_dependencies("kg_v1") == ["kg:tracecag:main@kg_v1", "policy:tracecag:card@card-v1"]


def _state(**over) -> dict:
    state = {
        "user_input": "What is the past simple?",
        "session_id": "s",
        "user_id": "u1",
        "retrieval_policy": "full",
        "learner_profile": {"level": "B1", "native_language": "Vietnamese"},
        "conversation_history": [],
        "diagnosis_root_causes": ["concept:grammar.past_simple"],
        "diagnosis_errors": [],
        "diagnosis_confidence": 0.5,
        "kg_seed_concepts": ["concept:grammar.past_simple"],
        "kg_expanded_nodes": [],
        "learner_concept_states": {"concept:grammar.past_simple": {"mastery_probability": 0.5}},
    }
    state.update(over)
    return state


@pytest.fixture()
def pipeline(monkeypatch):
    monkeypatch.setattr(KnowledgeGraphServiceV3, "get_kg_content_version", lambda self: "kg_v1")
    monkeypatch.setattr("api.services.kg_service_v3.get_kg_service", lambda: mock.Mock(
        get_kg_content_version=lambda: "kg_v1", query_concepts=lambda *a, **k: []))
    monkeypatch.setattr(retrieve_mod, "_get_retrieval_v3", mock.AsyncMock(return_value=mock.Mock(
        retrieve=mock.AsyncMock(return_value=mock.Mock(vector_hits=[])))))
    monkeypatch.setattr(retrieve_mod, "_kg_cache_get", lambda key: None)
    monkeypatch.setattr(retrieve_mod, "_kg_cache_set", lambda key, data: None)
    monkeypatch.setattr(retrieve_mod, "publish_dependency_version", mock.AsyncMock())


async def _run(mode: str, doc: dict | None, monkeypatch, **over):
    monkeypatch.setattr(settings, "TRACECAG_CONCEPT_CARD_MODE", mode)
    with mock.patch.object(cards, "_fetch", autospec=True, return_value=doc) as fetch:
        out = await retrieve_mod.retrieve_node(_state(**over))
    return out, fetch


@pytest.mark.asyncio
async def test_shadow_never_changes_retrieved_context(pipeline, monkeypatch):
    off, _ = await _run("off", None, monkeypatch)
    shadow, fetch = await _run("shadow", _doc("approved"), monkeypatch)
    assert shadow["retrieved_context"] == off["retrieved_context"]
    assert fetch.call_count == 1
    assert shadow["card_lookup"]["hit"] is True and shadow["card_lookup"]["served"] is False
    assert shadow["card_lookup"]["band"] == "developing"
    assert shadow["card_lookup"]["concept_source"] == "root_cause"
    assert "concept_card" not in shadow["retrieval_meta"]
    assert off["card_lookup"] == {}


@pytest.mark.asyncio
async def test_on_serves_approved_only(pipeline, monkeypatch):
    served, _ = await _run("on", _doc("approved"), monkeypatch)
    assert "Past simple is for finished actions." in served["retrieved_context"]
    assert served["retrieval_meta"]["concept_card"]["served"] is True
    cards.clear_cache()
    draft, _ = await _run("on", _doc("draft"), monkeypatch)
    assert "Past simple is for finished actions." not in draft["retrieved_context"]
    assert draft["card_lookup"]["would_hit_any_status"] is True and draft["card_lookup"]["served"] is False


@pytest.mark.asyncio
async def test_lookup_skipped_for_benchmark_and_anonymous(pipeline, monkeypatch):
    _, fetch = await _run("on", _doc("approved"), monkeypatch, benchmark_metadata={"_benchmark_mode": "x"})
    assert fetch.call_count == 0
    _, fetch = await _run("on", _doc("approved"), monkeypatch, user_id=None)
    assert fetch.call_count == 0


@pytest.mark.asyncio
async def test_hyper_specific_seed_is_a_counted_miss_not_a_card_key(pipeline, monkeypatch):
    out, fetch = await _run("on", _doc("approved"), monkeypatch, diagnosis_root_causes=[],
                            kg_seed_concepts=["concept:grammar.to-go-to-buy-or-to-go-buy-575dcc05a3"])
    assert fetch.call_count == 0
    assert out["card_lookup"]["concept_source"] == "none" and out["card_lookup"]["served"] is False
    assert build_turn_metrics({"card_lookup": out["card_lookup"]})["card_concept_source"] == "none"


@pytest.mark.asyncio
async def test_mongo_failure_in_retrieve_is_a_miss(pipeline, monkeypatch):
    monkeypatch.setattr(settings, "TRACECAG_CONCEPT_CARD_MODE", "on")
    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=RuntimeError("down")):
        out = await retrieve_mod.retrieve_node(_state())
    assert out["card_lookup"]["reason"] == "error" and out["card_lookup"]["served"] is False


def test_default_mode_is_shadow():
    from api.core.config import Settings

    assert Settings.model_fields["TRACECAG_CONCEPT_CARD_MODE"].default == "shadow"
    assert Settings.model_fields["KG_SUBGRAPH_CACHE_TTL_SECONDS"].default == 604800


def test_turn_metrics_carry_ids_only():
    doc = build_turn_metrics({
        "kg_seed_concepts": ["a", "b", "c", "d", "e", "f"],
        "diagnosis_root_causes": ["r1", "r2", "r3", "r4"],
        "diagnosis_intent": "ask",
        "card_lookup": {"key": "k", "hit": False, "would_hit_any_status": True, "band": "new", "served": False},
    })
    assert doc["seed_concepts"] == ["a", "b", "c", "d", "e"]
    assert doc["root_causes"] == ["r1", "r2", "r3"]
    assert doc["intent"] == "ask" and doc["card_key"] == "k" and doc["card_hit"] is False
    assert doc["card_band"] == "new" and doc["card_any_status"] is True
    none = build_turn_metrics({})
    assert none["card_hit"] is None and none["card_key"] is None


def test_card_key_ignores_level_case() -> None:
    from api.services.trace_cag.concept_cards import card_key

    assert card_key("concept:grammar.x", "b1", "en", "new", "kg1", "card-v1") == card_key(
        "concept:grammar.x", "B1", "en", "new", "kg1", "card-v1"
    )


def test_cache_write_blocked_when_a_card_was_served():
    from api.services.trace_cag.generate import cache_write_allowed

    base = {"retrieval_trace": []}
    assert cache_write_allowed(base) is True
    assert cache_write_allowed({**base, "card_lookup": {"hit": True, "served": False}}) is True
    assert cache_write_allowed({**base, "card_lookup": {"hit": True, "served": True}}) is False


@pytest.mark.asyncio
async def test_seed_hits_are_measured_but_never_served_and_never_block_l0(pipeline, monkeypatch):
    from api.services.trace_cag.generate import cache_write_allowed

    seed_only = {"diagnosis_root_causes": [], "diagnosis_intent": "practice",
                 "kg_seed_concepts": ["concept:grammar.past_simple"]}
    out, _ = await _run("on", _doc("approved"), monkeypatch, **seed_only)
    look = out["card_lookup"]
    assert look["concept_source"] == "seed" and look["hit"] is True
    assert look["servable"] is False and look["served"] is False
    assert "Past simple is for finished actions." not in out["retrieved_context"]
    assert "concept_card" not in out["retrieval_meta"]
    assert cache_write_allowed({"retrieval_trace": [], "card_lookup": look}) is True
    assert build_turn_metrics({"card_lookup": look})["card_servable"] is False
    cards.clear_cache()
    served, _ = await _run("on", _doc("approved"), monkeypatch)
    assert served["card_lookup"]["servable"] is True and served["card_lookup"]["served"] is True
    assert cache_write_allowed({"retrieval_trace": [], "card_lookup": served["card_lookup"]}) is False


def test_only_root_cause_and_question_are_servable():
    for src, ok in [("root_cause", True), ("question", True), ("seed", False), ("none", False)]:
        look = cards.CardLookup(hit=True, card={}, key="k", band="new", reason="approved", concept_source=src)
        assert look.servable is ok
    assert cards.CardLookup(hit=False, card=None, key="k", band="new", reason="x", concept_source="root_cause").servable is False


@pytest.mark.asyncio
async def test_a_rejected_card_stops_being_served_within_the_recheck_window(monkeypatch):
    """`build_concept_cards.py --reject` runs in another process, so the served copy must be re-read soon."""
    clock = [1000.0]
    monkeypatch.setattr(cards.time, "monotonic", lambda: clock[0])
    stored = {"status": "approved"}

    async def fetch(key: str):
        return _doc(stored["status"])

    with mock.patch.object(cards, "_fetch", autospec=True, side_effect=fetch) as f:
        assert (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")).hit
        stored["status"] = "rejected"
        clock[0] += cards.APPROVED_RECHECK_S + 1
        assert not (await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")).hit
        clock[0] += cards.APPROVED_RECHECK_S + 1
        await cards.lookup_card("c:a", "B1", "vi", None, "kg_v1")
    assert f.call_count == 2, "a card that is not approved keeps the long cache window"
    assert cards.APPROVED_RECHECK_S <= 60 < cards.CACHE_TTL_S
