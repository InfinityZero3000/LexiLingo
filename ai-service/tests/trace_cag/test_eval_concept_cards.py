"""RQ6 harness: reproducible, two arms differing in one field, clean stop, resumable. No network."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_concept_cards as ev  # noqa: E402
from api.services.trace_cag.nodes_v2 import DIAGNOSIS_LABELS  # noqa: E402

CONCEPTS = sorted(v for v in DIAGNOSIS_LABELS.values() if v)
PAST = "concept:grammar.past_simple"


def test_plan_reaches_the_sample_target_and_is_reproducible():
    pairs = ev.plan_pairs(CONCEPTS, list(ev.LEVELS))
    assert ev.planned_items(pairs) == 20 * 4 * 3 + 10 >= 240
    assert pairs == ev.plan_pairs(CONCEPTS, list(ev.LEVELS))
    assert sum(p["kind"] == "question" for p in pairs) == 10


def test_bands_rotate_and_sample_ids_are_stable():
    pair = {"concept_id": PAST, "level": "A1", "kind": "error"}
    rows = ev.build_samples(pair, ["a", "b", "c", "d"], 1)
    assert [r["band"] for r in rows] == ["developing", "mastered", "new", "developing"]
    assert rows == ev.build_samples(pair, ["a", "b", "c", "d"], 1)


def test_ab_order_is_random_across_samples_but_reproducible():
    flags = [ev.first_order_on_first(42, f"s{i}") for i in range(200)]
    assert 60 < sum(flags) < 140
    assert flags == [ev.first_order_on_first(42, f"s{i}") for i in range(200)]
    assert flags != [ev.first_order_on_first(7, f"s{i}") for i in range(200)]


def _chat_returning(*winners):
    seen: list[str] = []

    async def chat(messages, kind):
        seen.append(messages[0]["content"])
        return json.dumps({"winner": winners[len(seen) - 1], "reason": "r"})

    return chat, seen


@pytest.mark.asyncio
async def test_judge_maps_positions_back_and_a_flip_is_a_tie():
    sample = {"id": "x1", "level": "B1", "band": "new", "concept_id": PAST, "text": "I go yesterday"}
    on_first = ev.first_order_on_first(42, "x1")
    consistent = ["A", "B"] if on_first else ["B", "A"]
    chat, seen = _chat_returning(*consistent)
    res = await ev.judge_pair(sample, "OFF", "ON", chat)
    assert res["outcome"] == "on" and res["on_first_in_pass1"] is on_first
    assert seen[0].index("ON") < seen[0].index("OFF") if on_first else seen[0].index("OFF") < seen[0].index("ON")
    chat2, _ = _chat_returning("A", "A")
    assert (await ev.judge_pair(sample, "OFF", "ON", chat2))["outcome"] == "tie"
    chat3, _ = _chat_returning("tie", "tie")
    assert (await ev.judge_pair(sample, "OFF", "ON", chat3))["outcome"] == "tie"


def test_bootstrap_ci_is_reproducible_and_brackets_the_mean():
    diffs = [1.0] * 30 + [-1.0] * 20 + [0.0] * 50
    a = ev.paired_bootstrap_ci(diffs, rounds=2000)
    assert a == ev.paired_bootstrap_ci(diffs, rounds=2000)
    mean, lo, hi = a
    assert mean == pytest.approx(0.10) and lo < mean < hi
    assert ev.paired_bootstrap_ci([], 10) == (0.0, 0.0, 0.0)
    assert ev.paired_bootstrap_ci([0.0] * 5, 100) == (0.0, 0.0, 0.0)


def _row(outcome, level="A1", band="new", off=1000, on=1200, source="root_cause"):
    return {"status": "done", "outcome": outcome, "level": level, "band": band, "concept_source": source,
            "prompt_tokens_off": off, "prompt_tokens_on": on}


def test_report_applies_the_preregistered_threshold_and_splits():
    rows = [_row("on")] * 40 + [_row("off", "B1", "mastered")] * 38 + [_row("tie")] * 20
    rows.append({"status": "skipped", "reason": "no_card"})
    rep = ev.build_report(rows, {})
    assert rep["n"] == 98 and rep["win"] == 40 and rep["loss"] == 38 and rep["tie"] == 20
    assert rep["skipped"] == {"no_card": 1} and rep["data_source"] == "synthetic_samples"
    assert rep["win_rate_diff"] == pytest.approx(2 / 98, abs=1e-4)
    assert rep["rq6_pass"] is (rep["win_rate_diff_ci95"][0] > -0.05)
    assert rep["prompt_tokens_mean_off"] == 1000 and rep["prompt_tokens_mean_on"] == 1200
    assert set(rep["by_level"]) == {"A1", "B1"} and rep["by_band"]["mastered"]["loss"] == 38
    bad = ev.build_report([_row("off")] * 50 + [_row("on")] * 5, {})
    assert bad["rq6_pass"] is False


def test_the_two_arms_differ_only_in_retrieved_context():
    raw = {"user_input": "x", "retrieved_context": "OLD", "retrieval_trace": [
        {"text": "e1"}, {"text": "ext", "is_external": True}, {"text": "e2"}], "learner_profile": {"level": "A1"}}
    off, on = ev.eval_states(raw, {"body": "BODY"}, PAST, "new")
    assert {k for k in off if off[k] != on.get(k)} == {"retrieved_context"} and set(off) == set(on)
    assert "BODY" in on["retrieved_context"] and "e1" in on["retrieved_context"] and "ext" not in on["retrieved_context"]


def _pipeline(state):
    p = mock.Mock()
    p.analyze = mock.AsyncMock(return_value=state)
    return p


STATE = {"user_input": "I go yesterday", "diagnosis_root_causes": [PAST], "kg_seed_concepts": [],
         "retrieved_context": "OLD", "retrieval_trace": [{"text": "e1"}], "learner_profile": {"level": "A1"},
         "diagnosis_errors": [], "conversation_history": [], "diagnosis_intent": "correct"}
SAMPLE = {"id": "s1", "level": "A1", "band": "new", "kind": "error", "concept_id": PAST, "text": "I go yesterday"}


@pytest.mark.asyncio
async def test_evaluate_sample_runs_the_pipeline_unpersonalised_and_scores():
    async def chat(messages, kind):
        if kind == "answer":
            return "answer"
        return json.dumps({"winner": "A", "reason": ""})

    async def fetch(key):
        return {"_id": key, "body": "CARD BODY"}

    pipe = _pipeline(STATE)
    row = await ev.evaluate_sample(SAMPLE, pipeline=pipe, kg_version="kg1", fetch_card=fetch, chat=chat,
                                   usage=lambda: {"prompt_tokens": 321})
    kwargs = pipe.analyze.await_args.kwargs
    assert "user_id" not in kwargs and kwargs["cache_policy"] == "off" and kwargs["return_raw_state"] is True
    assert row["status"] == "done" and row["concept_source"] == "root_cause" and row["prompt_tokens_on"] == 321
    assert row["outcome"] in {"on", "off", "tie"}


@pytest.mark.asyncio
async def test_missing_card_and_no_concept_are_skipped_not_scored():
    chat = mock.AsyncMock(return_value="x")
    fetch = mock.AsyncMock(return_value=None)
    row = await ev.evaluate_sample(SAMPLE, pipeline=_pipeline(STATE), kg_version="kg1", fetch_card=fetch, chat=chat,
                                   usage=lambda: {})
    assert row["reason"] == "no_card" and chat.await_count == 0
    none = await ev.evaluate_sample(SAMPLE, pipeline=_pipeline({**STATE, "diagnosis_root_causes": []}), kg_version="kg1",
                                    fetch_card=fetch, chat=chat, usage=lambda: {})
    assert none["reason"] == "no_concept"


@pytest.mark.asyncio
async def test_samples_are_resumable_and_budget_stop_keeps_finished_pairs(tmp_path):
    from _card_common import BudgetExhausted

    pairs = ev.plan_pairs(CONCEPTS[:2], ["A1", "A2"])
    path = tmp_path / "samples.jsonl"
    calls = {"n": 0}

    async def chat(messages, kind):
        calls["n"] += 1
        if calls["n"] == 3:
            raise BudgetExhausted("token ceiling reached")
        return json.dumps({"items": ["s1", "s2", "s3"]})

    with pytest.raises(BudgetExhausted):
        await ev.ensure_samples(pairs, path, chat, resume=False)
    assert len(ev._read_jsonl(path)) == 6
    calls["n"] = 10
    rows = await ev.ensure_samples(pairs, path, chat, resume=True)
    assert len(rows) == ev.planned_items(pairs) and len({r["id"] for r in rows}) == len(rows)
    assert calls["n"] == 10 + len(pairs) - 2


@pytest.mark.asyncio
async def test_main_dry_run_calls_nothing(capsys):
    with mock.patch.object(ev, "make_chat", autospec=True) as mk:
        assert await ev.main([]) == 0
    mk.assert_not_called()
    out = capsys.readouterr().out
    assert "samples=250" in out and "dry-run" in out
