"""RQ6 harness: reproducible, two arms differing in one field, clean stop, resumable. No network."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_concept_cards as ev  # noqa: E402
from api.services.trace_cag import concept_cards as cc  # noqa: E402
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


def _scoring_chat():
    async def chat(messages, kind):
        if kind == "answer":
            return "answer"
        return json.dumps({"winner": "A", "reason": ""})

    return chat


QUESTION_STATE = {**STATE, "user_input": "When do I use the past simple?", "diagnosis_root_causes": [],
                  "diagnosis_intent": "ask", "kg_seed_concepts": [PAST]}
QUESTION_SAMPLE = {**SAMPLE, "id": "q1", "kind": "question", "text": "When do I use the past simple?"}


@pytest.mark.asyncio
async def test_a_seed_concept_is_not_judged_because_production_never_serves_it():
    fetch = mock.AsyncMock(return_value={"_id": "k", "body": "B"})
    chat = mock.AsyncMock(return_value="x")
    miss = cc.MapOutcome(None, "no_concept", top=PAST, sim=0.2, margin=0.01)
    with mock.patch.object(cc, "_map_question", autospec=True, return_value=miss) as mapper:
        row = await ev.evaluate_sample(QUESTION_SAMPLE, pipeline=_pipeline(QUESTION_STATE), kg_version="kg1",
                                       fetch_card=fetch, chat=chat, usage=lambda: {})
    mapper.assert_awaited_once_with("When do I use the past simple?", None)
    assert row == {**row, "status": "skipped", "reason": "not_servable", "concept_source": "seed", "map_reason": "no_concept"}
    assert fetch.await_count == 0 and chat.await_count == 0


@pytest.mark.asyncio
async def test_a_question_hit_is_judged_with_its_similarity():
    hit = cc.MapOutcome((PAST, 0.61234, 0.2), "ok", PAST, 0.6123, 0.2, "thread")
    state = {k: v for k, v in QUESTION_STATE.items() if k not in ("user_input", "learner_profile")}
    pipe = _pipeline(state)
    with mock.patch.object(cc, "_map_question", autospec=True, return_value=hit) as mapper:
        row = await ev.evaluate_sample(QUESTION_SAMPLE, pipeline=pipe, kg_version="kg1",
                                       fetch_card=mock.AsyncMock(return_value={"_id": "k", "body": "B"}),
                                       chat=_scoring_chat(), usage=lambda: {"prompt_tokens": 5})
    mapper.assert_awaited_once_with(QUESTION_SAMPLE["text"], None)
    assert row["status"] == "done" and row["concept_source"] == "question" and row["concept_id"] == PAST
    assert row["question_sim"] == 0.6123 and row["map_reason"] == "ok"


@pytest.mark.asyncio
async def test_a_root_cause_skips_the_mapper_like_production():
    with mock.patch.object(cc, "_map_question", autospec=True) as mapper:
        row = await ev.evaluate_sample(SAMPLE, pipeline=_pipeline(STATE), kg_version="kg1",
                                       fetch_card=mock.AsyncMock(return_value={"_id": "k", "body": "B"}),
                                       chat=_scoring_chat(), usage=lambda: {})
    mapper.assert_not_called()
    assert row["concept_source"] == "root_cause" and "map_reason" not in row and "question_sim" not in row


def test_rq6_cannot_pass_below_the_preregistered_minimum():
    small = ev.build_report([_row("on")] * 150, {})
    assert small["n_servable"] == 150 and small["win_rate_diff_ci95"][0] > -0.05
    assert small["meets_min_n"] is False and small["rq6_pass"] is False and small["min_n"] == 200
    big = ev.build_report([_row("on")] * 200 + [{"status": "skipped", "reason": "empty_answer"}], {})
    assert big["meets_min_n"] is True and big["rq6_pass"] is True and big["servable_rate"] == 1.0


def test_report_only_on_a_legacy_checkpoint_drops_seed_rows(tmp_path):
    rows = ([_row("on", source="root_cause")] * 3 + [_row("on", source="question")] * 2
            + [_row("off", source="seed")] * 4 + [{"status": "skipped", "reason": "no_concept"}])
    ckpt = tmp_path / "results.jsonl"
    ev._append_jsonl(ckpt, rows)
    report_path = tmp_path / "report.json"
    assert asyncio.run(ev.main(["--report-only", "--checkpoint", str(ckpt), "--report", str(report_path)])) == 0
    rep = json.loads(report_path.read_text())
    assert rep["n_servable"] == 5 and rep["win"] == 5 and rep["loss"] == 0
    assert rep["skipped"] == {"not_servable": 4, "no_concept": 1} and rep["servable_rate"] == 0.5
    assert set(rep["by_card_source"]) == {"root_cause", "question"} and rep["rq6_pass"] is False


def test_later_rounds_ask_a_question_per_concept_and_leave_round_zero_alone():
    levels = list(ev.LEVELS)
    assert ev.plan_round(CONCEPTS, levels, 0) == ev.plan_pairs(CONCEPTS, levels)
    r1 = ev.plan_round(CONCEPTS, levels, 1)
    assert r1 == ev.plan_round(CONCEPTS, levels, 1) and r1 != ev.plan_round(CONCEPTS, levels, 2)
    assert sum(p["kind"] == "question" for p in r1) == len(CONCEPTS) and all(p["round"] == 1 for p in r1)
    pair = {"concept_id": PAST, "level": "A1", "kind": "error"}
    assert ev.build_samples(pair, ["a"], 0)[0]["id"] == ev.sample_id(PAST, "A1", "error", 0)
    assert "round" not in ev.build_samples(pair, ["a"], 0)[0]
    assert ev.build_samples({**pair, "round": 1}, ["a"], 0)[0]["id"] != ev.sample_id(PAST, "A1", "error", 0)


@pytest.mark.asyncio
async def test_target_servable_adds_rounds_and_resume_never_rejudges(tmp_path):
    from _card_common import BudgetExhausted

    concepts, levels = CONCEPTS[:2], ["A1"]
    samples_path, ckpt = tmp_path / "samples.jsonl", tmp_path / "results.jsonl"
    texts = {"n": 0}

    async def chat(messages, kind):
        texts["n"] += 1
        return json.dumps({"items": [f"t{texts['n']}-{i}" for i in range(3)]})

    evaluated: list[str] = []

    async def evaluate(s):
        evaluated.append(s["id"])
        if len(evaluated) == 9:
            raise BudgetExhausted("token ceiling reached")
        judged = s["kind"] == "question"
        return {"id": s["id"], "status": "done" if judged else "skipped",
                "concept_source": "question" if judged else "none", **({} if judged else {"reason": "no_concept"})}

    kw = dict(seed=42, samples_path=samples_path, ckpt=ckpt, chat=chat, evaluate=evaluate, target=4, max_rounds=5)
    with pytest.raises(BudgetExhausted):
        await ev.run_rounds(concepts, levels, resume=False, **kw)
    first = list(evaluated)
    assert len(ev._read_jsonl(ckpt)) == 8
    judged = await ev.run_rounds(concepts, levels, resume=True, **kw)
    assert judged == 5
    assert len(evaluated) == len(set(evaluated)) + 1 and evaluated[9] == first[8]
    samples = ev._read_jsonl(samples_path)
    assert len({s["id"] for s in samples}) == len(samples)
    assert {s.get("round", 0) for s in samples} == {0, 1, 2}
    rows = ev._read_jsonl(ckpt)
    assert len({r["id"] for r in rows}) == len(rows) and sum(map(ev.is_judged, rows)) == 5
    round0 = [s["id"] for s in samples if "round" not in s]
    expected0 = [r["id"] for p in ev.plan_pairs(concepts, levels) for r in ev.build_samples(p, ["x"] * (3 if p["kind"] == "error" else 1), 0)]
    assert round0 == expected0
