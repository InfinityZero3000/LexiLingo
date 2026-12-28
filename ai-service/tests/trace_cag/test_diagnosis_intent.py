from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest import mock

import pytest

from api.services.model_gateway import ModelGateway
from api.services.trace_cag import concept_cards, nodes_v2, turn_metrics


def _diagnose_with_intent(intent: Any) -> dict[str, Any]:
    reply = json.dumps({
        "errors": [], "intent": intent, "fluency_score": 0.9, "grammar_score": 0.9, "confidence": 0.9,
        "facts": {"preferred_name": "", "occupation": "", "goal": "", "interests": ""},
    })
    gateway = mock.create_autospec(ModelGateway, instance=True)
    gateway.execute_task.return_value = {"success": True, "data": reply}
    with mock.patch.object(nodes_v2, "get_gateway", autospec=True, return_value=gateway):
        return asyncio.run(nodes_v2.diagnose_node({
            "user_input": "I went to school yesterday.", "session_id": "s", "learner_profile": {"level": "B1"},
        }))


@pytest.mark.parametrize("intent", ["correct", "explain", "practice", "ask"])
def test_a_known_intent_passes_through(intent):
    assert _diagnose_with_intent(intent)["diagnosis_intent"] == intent


def test_intent_spelling_is_normalised():
    assert _diagnose_with_intent(" Ask ")["diagnosis_intent"] == "ask"


@pytest.mark.parametrize("intent", [
    "My name is Lan and I live in Hanoi",
    ["ask"],
    {"type": "ask"},
    None,
    7,
])
def test_anything_outside_the_closed_set_becomes_correct(intent):
    out = _diagnose_with_intent(intent)

    assert out["diagnosis_intent"] == "correct"
    assert concept_cards.question_wanted(out) is True


def test_turn_metrics_never_store_free_text_as_intent():
    doc = turn_metrics.build_turn_metrics({"diagnosis_intent": "SECRET learner words"})

    assert doc["intent"] is None
    assert "SECRET" not in repr(doc)


@pytest.mark.parametrize("intent", ["correct", "explain", "practice", "ask", "unknown"])
def test_turn_metrics_keep_closed_set_intents(intent):
    assert turn_metrics.build_turn_metrics({"diagnosis_intent": intent})["intent"] == intent


def test_turn_metrics_survive_an_unhashable_intent():
    assert turn_metrics.build_turn_metrics({"diagnosis_intent": ["ask"]})["intent"] is None
