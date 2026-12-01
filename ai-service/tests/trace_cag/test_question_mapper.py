"""Question -> concept mapping: closed descriptions, thresholds, ordering, bounded latency, calibration maths."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

import api.services.trace_cag.concept_cards as cards
import api.services.trace_cag.retrieve as retrieve_mod
from api.services.embedding_service_v3 import EmbeddingServiceV3
from api.services.trace_cag.turn_metrics import build_turn_metrics

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import calibrate_question_mapper as cal  # noqa: E402

A_AN = "concept:grammar.articles_a_an"
PAST = "concept:grammar.past_simple"
SEED_CONCEPT = "concept:grammar.passive_voice"
CLOSED = sorted(cards.card_concepts())


class FakeEmbedder:
    """One axis per closed concept; a text lights up the axes whose id-word it contains."""

    def __init__(self, delay: float = 0.0) -> None:
        self._fallback_mode = False
        self.delay = delay
        self.calls = 0

    def _vec(self, text: str) -> np.ndarray:
        v = np.full(len(CLOSED), 0.01, dtype=np.float32)
        t = text.lower()
        for i, cid in enumerate(CLOSED):
            key = cid.split(".")[-1].replace("_", " ")
            if key in t or (cid == A_AN and " a and an" in t) or (cid == PAST and "yesterday" in t):
                v[i] = 1.0
        return v

    def embed_texts(self, texts):
        self.calls += 1
        return np.stack([self._vec(t) for t in texts])

    def embed_text(self, text):
        if self.delay:
            time.sleep(self.delay)
        return self._vec(text)


@pytest.fixture()
def embedder(monkeypatch):
    cards.reset_question_cache()
    fake = FakeEmbedder()
    monkeypatch.setattr(retrieve_mod, "_retrieval_v3_instance", mock.Mock(embedder=fake))
    yield fake
    cards.reset_question_cache()


def test_every_closed_concept_has_a_description_and_only_those():
    assert set(cards.CARD_CONCEPT_DESCRIPTIONS) == set(cards.card_concepts())
    for text in cards.CARD_CONCEPT_DESCRIPTIONS.values():
        assert len(text) > 40 and text.count(";") >= 2


def test_thresholds_are_the_calibrated_pair():
    # Changing them needs a new calibration report (scripts/calibrate_question_mapper.py), not a hand edit.
    assert (cards.QUESTION_SIM_MIN, cards.QUESTION_MARGIN_MIN) == (0.31, 0.11)


def test_rank_vector_gives_top_one_and_margin():
    ids = ["a", "b"]
    m = np.array([[1, 0], [0.6, 0.8]], dtype=np.float32)
    cid, sim, margin = cards.rank_vector([1, 0], m, ids)
    assert cid == "a" and sim == pytest.approx(1.0) and margin == pytest.approx(0.4, abs=1e-5)


@pytest.mark.asyncio
async def test_question_maps_only_above_both_thresholds(embedder, monkeypatch):
    hit = await cards.question_concept("Can you explain when to use a and an?")
    assert hit and hit[0] == A_AN and hit[1] > 0.9 and hit[2] > 0.5
    assert await cards.question_concept("hello how are you today") is None
    monkeypatch.setattr(cards, "QUESTION_MARGIN_MIN", 0.9)
    assert await cards.question_concept("Can you explain when to use a and an?") is None


@pytest.mark.asyncio
async def test_no_model_loaded_or_hash_fallback_means_no_mapping(embedder, monkeypatch):
    embedder._fallback_mode = True
    assert await cards.question_concept("when to use a and an") is None
    cards.reset_question_cache()
    monkeypatch.setattr(retrieve_mod, "_retrieval_v3_instance", None)
    assert await cards.question_concept("when to use a and an") is None


def test_pick_order_root_cause_then_question_then_seed():
    q = (A_AN, 0.8, 0.3)
    base = {"kg_seed_concepts": [SEED_CONCEPT], "diagnosis_root_causes": [], "diagnosis_intent": "ask"}
    assert cards.pick_concept_with_source({**base, "diagnosis_root_causes": [PAST]}, q) == (PAST, "root_cause")
    assert cards.pick_concept_with_source(base, q) == (A_AN, "question")
    assert cards.pick_concept_with_source(base, None) == (SEED_CONCEPT, "seed")
    assert cards.pick_concept_with_source({**base, "diagnosis_intent": "correct"}, q) == (A_AN, "question")
    off_set = {**base, "diagnosis_intent": "correct", "diagnosis_root_causes": ["concept:error.spelling"]}
    assert cards.pick_concept_with_source(off_set, q) == (SEED_CONCEPT, "seed")
    assert cards.pick_concept_with_source({}, None) == ("", "none")


def _state(**over):
    s = {"user_input": "Can you explain when to use a and an?", "diagnosis_intent": "ask", "diagnosis_root_causes": [],
         "kg_seed_concepts": ["concept:grammar.when-to-use-and-or-or-1234"], "learner_profile": {"level": "A1", "native_language": "vi"},
         "learner_concept_states": {}}
    s.update(over)
    return s


@pytest.mark.asyncio
async def test_lookup_uses_the_question_and_records_similarity(embedder):
    cards.clear_cache()
    with mock.patch.object(cards, "_kg_version", autospec=True, return_value="kg"), \
         mock.patch.object(cards, "_fetch", autospec=True, return_value=None):
        out = await cards.lookup_for_state(_state())
    assert out.concept_id == A_AN and out.concept_source == "question" and out.question_sim > 0.9
    assert out.as_state()["question_sim"] == out.question_sim
    assert build_turn_metrics({"card_lookup": out.as_state()})["card_question_sim"] == out.question_sim
    assert build_turn_metrics({"card_lookup": {}})["card_question_sim"] is None


@pytest.mark.asyncio
async def test_a_closed_root_cause_never_embeds(embedder):
    with mock.patch.object(cards, "_kg_version", autospec=True, return_value="kg"), \
         mock.patch.object(cards, "_fetch", autospec=True, return_value=None):
        out = await cards.lookup_for_state(_state(diagnosis_root_causes=[PAST]))
    assert out.concept_source == "root_cause" and embedder.calls == 0


@pytest.mark.asyncio
async def test_slow_or_failing_embedding_falls_back_inside_the_budget(embedder, monkeypatch):
    seed = _state(kg_seed_concepts=[SEED_CONCEPT])
    embedder.delay = 0.5
    cards.clear_cache()
    start = time.monotonic()
    with mock.patch.object(cards, "_kg_version", autospec=True, return_value="kg"), \
         mock.patch.object(cards, "_fetch", autospec=True, return_value=None):
        out = await cards.lookup_for_state(seed)
    assert time.monotonic() - start < 0.25
    assert (out.concept_id, out.concept_source) == (SEED_CONCEPT, "seed") and out.question_sim is None
    with mock.patch.object(cards, "question_concept", autospec=True, side_effect=RuntimeError("boom")), \
         mock.patch.object(cards, "_kg_version", autospec=True, return_value="kg"), \
         mock.patch.object(cards, "_fetch", autospec=True, return_value=None):
        out2 = await cards.lookup_for_state(seed)
    assert out2.concept_source == "seed"


def test_wilson_interval():
    lo, hi = cal.wilson(90, 100)
    assert 0.82 < lo < 0.84 and 0.94 < hi < 0.96
    assert cal.wilson(0, 0) == (0.0, 0.0) and cal.wilson(10, 10)[1] == 1.0


def _r(label, pred, sim, margin, text="t"):
    return {"label": label, "pred": pred, "sim": sim, "margin": margin, "text": text}


def test_a_mapped_negative_counts_as_wrong_and_thresholds_maximise_coverage_at_target():
    rows = [_r(A_AN, A_AN, 0.80, 0.3)] * 9 + [_r(A_AN, A_AN, 0.60, 0.1)] * 3 + [_r(PAST, A_AN, 0.58, 0.06)] \
        + [_r(None, A_AN, 0.57, 0.06)] * 2 + [_r(None, PAST, 0.30, 0.0)] * 5
    loose = cal.evaluate(rows, 0.2, 0.0)
    assert loose["mapped"] == 20 and loose["correct"] == 12 and loose["precision"] == pytest.approx(0.6)
    sim, margin = cal.choose_thresholds(rows)
    best = cal.evaluate(rows, sim, margin)
    assert best["precision"] >= 0.9 and best["correct"] == 12 and sim > 0.58
    assert cal.choose_thresholds([_r(None, A_AN, 0.9, 0.5)] * 5) is None


def test_split_is_seeded_stratified_and_disjoint():
    rows = [{"text": f"{i}", "label": CLOSED[i % 20], "kind": "positive"} for i in range(160)] + \
           [{"text": f"n{i}", "label": None, "kind": "greeting"} for i in range(20)]
    a1, b1 = cal.split_rows(rows)
    a2, b2 = cal.split_rows(rows)
    assert a1 == a2 and b1 == b2 and len(a1) + len(b1) == 180
    assert not {r["text"] for r in a1} & {r["text"] for r in b1}
    assert {r["label"] for r in a1} == {r["label"] for r in b1}


@pytest.mark.asyncio
async def test_dry_run_calls_nothing_and_write_runs_with_fakes(tmp_path, capsys):
    with mock.patch.object(cal, "make_chat", autospec=True) as mk:
        assert await cal.main([]) == 0
    mk.assert_not_called()
    assert "positives=160 negatives=80" in capsys.readouterr().out

    async def chat(messages):
        text = messages[0]["content"]
        if "explain" in text:
            cid = next(c for c in CLOSED if c.split(".")[-1].replace("_", " ") in text)
            items = [f"please explain {cid.split('.')[-1].replace('_', ' ')} {i}" for i in range(8)]
        else:
            items = [f"hello there {i}" for i in range(20)]
        return json.dumps({"items": [{"text": t, "level": "A1"} for t in items]})

    out = tmp_path / "r.json"
    code = await cal.main(["--write", "--data-file", str(tmp_path / "d.jsonl"), "--report", str(out)],
                          chat=chat, embedder=FakeEmbedder())
    rep = json.loads(out.read_text())
    assert code == 0 and rep["thresholds"]["calibrated"] and rep["test"]["precision"] == 1.0
    assert rep["test"]["negatives_mapped"] == 0 and len((tmp_path / "d.jsonl").read_text().splitlines()) == 240
    again = await cal.main(["--from-data", str(tmp_path / "d.jsonl"), "--report", str(tmp_path / "r2.json")],
                           chat=mock.Mock(), embedder=FakeEmbedder())
    assert again == 0
