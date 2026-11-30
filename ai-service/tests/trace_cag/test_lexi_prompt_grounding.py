"""A prod A/B test showed Lexi telling blank accounts what they had "said" (teaching sentences from the KG), calling them
by invented names, and answering every level alike. These pin the prompt wording, the recall gate and level-aware retrieval."""
from __future__ import annotations

from unittest.mock import AsyncMock, create_autospec

import numpy as np
import pytest

import api.services.retrieval_service_v3 as rs_module
import api.services.trace_cag.retrieve as retrieve_mod
from api.models.v3_schemas import RetrievalBundleV3, V3PipelineContext, VectorHit
from api.services.learner_card import detect_learner_intents, render_card_facts
from api.services.trace_cag.generate import build_generation_prompt
from api.services.trace_cag.kg_utils import cefr_level_boost, kg_concept_text

STORY_NODE = "phrase:story_exam_prep_schedule_request"
HEADER = "--- Reference material (teaching examples and word facts; the learner did NOT say these) ---"
NO_RECORD = "You have no record of earlier conversations with this learner."


def _prompt(profile=None, history=None, context="", level="B1"):
    state = {
        "user_input": "What did I tell you about my exam or plans?",
        "diagnosis_errors": [],
        "diagnosis_intent": "ask",
        "retrieved_context": context,
        "learner_profile": {"level": level, **(profile or {})},
        "conversation_history": history or [],
    }
    return build_generation_prompt(state)[0]


def test_phrase_node_is_rendered_as_a_labelled_example_sentence():
    text = kg_concept_text("I made a revision schedule.", "exam phrase", "B2", STORY_NODE, label="Related concept (is_a)")
    assert text == 'Example sentence (B2): "I made a revision schedule."'
    assert kg_concept_text("The forecast says it'll rain.", "", "B1", "phrase:story_x") == 'Example sentence (B1): "The forecast says it\'ll rain."'


def test_other_ids_keep_their_text():
    assert kg_concept_text("about", "prep", "A1", "concept:vocab.word.about") == "Concept: about (CEFR A1). Keywords: prep"
    assert kg_concept_text("account", "", "C1", "vocabulary:story_x_account") == "Concept: account (CEFR C1)"


def test_blank_account_prompt_labels_reference_material_and_admits_no_record():
    prompt = _prompt(context=kg_concept_text("I made a revision schedule.", "", "B2", STORY_NODE))
    assert HEADER in prompt
    assert "Never present them as the learner's own experiences, plans, history or skills." in prompt
    assert 'Example sentence (B2): "I made a revision schedule."' in prompt
    assert NO_RECORD in prompt
    assert "Knowledge Graph Context" not in prompt
    assert prompt.index(HEADER) < prompt.index("I made a revision schedule.")


@pytest.mark.parametrize(
    "profile,history",
    [
        ({"memory": "Known facts: goal IELTS"}, None),
        ({"learner_facts": "--- Learner Facts ---\nName: Minh"}, None),
        ({"session_recap": "my exam"}, None),
        (None, [{"role": "user", "content": "hi"}]),
        (None, [{"user": "hi", "ai": "hello"}]),
    ],
)
def test_no_record_line_is_absent_when_anything_is_on_record(profile, history):
    assert NO_RECORD not in _prompt(profile=profile, history=history)


def test_name_rule_present_and_no_name_without_a_profile_name():
    prompt = _prompt()
    assert "Use a name only if it appears in the learner facts, account profile or memory" in prompt
    assert "never fall back on a default or placeholder name" in prompt
    for invented in ("Lan", "Linh", "Mai"):
        assert invented not in prompt


def test_levels_get_different_guidance_beyond_the_label():
    a2, c1 = _prompt(level="A2"), _prompt(level="C1")
    assert "Level guidance for A2:" in a2 and "Level guidance for C1:" in c1
    strip = lambda p, lvl: p.replace(lvl, "")
    assert strip(a2, "A2") != strip(c1, "C1")
    assert "8-12 words" in a2 and "8-12 words" not in c1
    assert "sophisticated vocabulary" in c1


def test_unknown_level_adds_no_guidance_line():
    assert "Level guidance" not in _prompt(level="Z9")


def test_recall_questions_trigger_the_never_invent_block():
    for question in (
        "What did I tell you about my exam or plans?",
        "Do you remember me?",
        "did I mention my job?",
        "Last time I said something about travel",
        "Bạn có nhớ mình đã kể gì không?",
    ):
        assert "recall" in detect_learner_intents(question), question
    block = render_card_facts({"display_name": "x"}, {"recall"})
    assert "never invent a fact that is not listed here" in block
    assert "nothing else" in block
    assert "recall" not in detect_learner_intents("What is the past tense of go?")


def test_existing_intents_are_unchanged_by_the_recall_patterns():
    assert detect_learner_intents("How do I use the present perfect?") == set()
    assert "identity" in detect_learner_intents("what's my name?")


def test_boost_is_the_one_used_by_query_concepts():
    assert [cefr_level_boost(lvl, "B1") for lvl in ("B1", "A2", "B2", "A1", "C2")] == [1.0, 0.8, 0.8, 0.6, 0.6]
    assert cefr_level_boost(None, None) == 1.0


class _Embedder:
    def embed_texts(self, texts):
        return np.stack([self._one(t) for t in texts])

    def embed_text(self, text):
        return self._one(text)

    @staticmethod
    def _one(text):
        v = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        if "near" in (text or ""):
            v = np.array([1.0, 0.05, 0.0], dtype=np.float32)
        return v / np.linalg.norm(v)


@pytest.fixture()
def service():
    svc = rs_module.RetrievalServiceV3.__new__(rs_module.RetrievalServiceV3)
    svc.config = rs_module.RetrievalConfig()
    svc.embedder = _Embedder()
    svc._concept_cache = {
        "concept:grammar.far": {"title": "far node", "keywords": "x", "level": "C1"},
        "concept:grammar.same": {"title": "same node", "keywords": "x", "level": "A2"},
        "concept:grammar.unlabelled-a87a422d3f": {"title": "unlabelled node", "keywords": "x", "level": "B1"},
    }
    # Same cosine for all three: only the level can separate them.
    svc._concept_embeddings = {cid: _Embedder._one("x") for cid in svc._concept_cache}
    svc.kg = create_autospec(rs_module.KnowledgeGraphServiceV3, instance=True)
    svc.kg.get_concepts.return_value = svc._concept_cache
    return svc


def test_dense_retrieval_prefers_the_learners_level(service):
    ids = lambda level: [h.id for h in service._semantic_retrieval("q", limit=3, learner_level=level)]
    assert ids("A2")[0] == "concept:grammar.same"
    assert ids("A2").index("concept:grammar.same") < ids("A2").index("concept:grammar.far")
    assert ids("C1")[0] == "concept:grammar.far"


def test_dense_retrieval_without_a_level_is_unchanged(service):
    hits = service._semantic_retrieval("q", limit=3)
    assert [h.id for h in hits] == list(service._concept_cache)
    assert [h.id for h in service._semantic_retrieval("q", limit=3, learner_level="")] == [h.id for h in hits]


def test_level_does_not_move_the_similarity_threshold_or_the_reported_score(service):
    service.config.min_similarity = 0.99
    hits = service._semantic_retrieval("q", limit=3, learner_level="A1")
    assert len(hits) == 3 and all(h.score == pytest.approx(1.0) for h in hits)


def test_unlabelled_concepts_are_neither_boosted_nor_demoted(service):
    ids = [h.id for h in service._semantic_retrieval("q", limit=3, learner_level="C2")]
    assert ids[0] == "concept:grammar.unlabelled-a87a422d3f"


class _Capture:
    def __init__(self):
        self.ctx = None

    async def retrieve(self, user_input, seed_nodes, ctx):
        self.ctx = ctx
        return RetrievalBundleV3(query=user_input, vector_hits=[VectorHit(id="vec:1", score=0.8, snippet="v")])


def _state(**extra):
    return {
        "user_input": "tell me about hotels",
        "session_id": "s",
        "user_id": "u",
        "retrieval_policy": "full",
        "learner_profile": {"level": "A2"},
        "conversation_history": [],
        "diagnosis_root_causes": ["concept:a", "concept:b", "concept:c"],
        "diagnosis_errors": [],
        "diagnosis_confidence": 0.5,
        "kg_seed_concepts": [],
        "kg_expanded_nodes": [],
        **extra,
    }


@pytest.fixture()
def capture(monkeypatch):
    cap = _Capture()
    monkeypatch.setattr(retrieve_mod, "_get_retrieval_v3", AsyncMock(return_value=cap))
    monkeypatch.setattr(retrieve_mod, "_kg_cache_get", lambda key: None)
    monkeypatch.setattr(retrieve_mod, "_kg_cache_set", lambda key, data: None)
    return cap


@pytest.mark.asyncio
async def test_chat_turn_hands_the_learner_level_to_dense_retrieval(capture):
    await retrieve_mod.retrieve_node(_state())
    assert isinstance(capture.ctx, V3PipelineContext) and capture.ctx.learner_level == "A2"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [{"benchmark_task": "multihop_qa"}, {"benchmark_context": "ctx"}, {"benchmark_metadata": {"_benchmark_mode": "x"}}],
)
async def test_benchmark_turns_never_get_a_level(capture, extra):
    await retrieve_mod.retrieve_node(_state(**extra))
    assert capture.ctx is not None and capture.ctx.learner_level is None
