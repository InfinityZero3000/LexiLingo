"""R5 ablation contract tests; no provider or backend requests."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eval_learner_overlay_ablation as ev


@pytest.fixture
def concepts():
    return sorted(set(ev.resolve_concepts("closed")) & set(ev.load_catalog()))


@pytest.fixture
def sample(concepts):
    return next(s for s in ev.make_samples(concepts) if s["has_error"])


@pytest.fixture
def catalog():
    return ev.load_catalog()


def test_samples_are_deterministic_sparse_and_use_real_concepts(concepts):
    rows = ev.make_samples(concepts)
    assert rows == ev.make_samples(list(reversed(concepts)), seed=42)
    assert rows != ev.make_samples(concepts, seed=43)
    assert len(rows) == 120 and len({s["learner_id"] for s in rows}) == 40
    assert len({s["id"] for s in rows}) == 120
    assert any(s["has_error"] for s in rows)
    for row in rows:
        assert row["level"] in {"A1", "A2", "B1", "B2"}
        states = row["learner_concept_states"]
        assert len(states) == 4 < len(concepts) and set(states) <= set(concepts)
        weak = [s for s in states.values() if s["mastery_probability"] < .5]
        strong = [s for s in states.values() if s["mastery_probability"] >= .5]
        assert len(weak) == len(strong) == 2
        assert all(.1 <= s["mastery_probability"] <= .35 and s["error_count"] >= 2 for s in weak)
        assert all(.8 <= s["mastery_probability"] <= .95 for s in strong)
    assert rows[2]["concept_id"] not in rows[2]["learner_concept_states"]


@pytest.mark.asyncio
async def test_arms_only_change_learner_state_and_never_call_backend(sample, catalog):
    from api.clients import learner_state_client as client
    from api.core.config import settings
    from api.services.trace_cag import nodes_v2, retrieve
    original_load = nodes_v2._load_learner_concept_overlay
    original_retrieve = retrieve.retrieve_node
    loads, inputs = [], []

    async def observe_load(state, merged):
        reader = client.read_learner_state
        before = reader.await_count
        result = await original_load(state, merged)
        loads.append((settings.LEARNER_STATE_MODE, reader.await_count - before, deepcopy(result)))
        return result

    async def observe_retrieve(state):
        inputs.append(deepcopy(state))
        return await original_retrieve(state)

    with mock.patch.object(nodes_v2, "_load_learner_concept_overlay", autospec=True, side_effect=observe_load), \
         mock.patch.object(retrieve, "retrieve_node", autospec=True, side_effect=observe_retrieve), \
         mock.patch.object(client.LearnerStateClient, "batch_get", autospec=True,
                           side_effect=AssertionError("real backend forbidden")) as backend:
        before = deepcopy(sample)
        arms = await ev.retrieve_arms(sample, catalog)
    backend.assert_not_called()
    assert sample == before
    assert loads[0][:2] == ("off", 0) and loads[0][2].get("learner_concept_states", {}) == {}
    assert loads[1][:2] == ("read", 1)
    assert loads[1][2]["learner_concept_states"] == sample["learner_concept_states"]
    off, read = inputs
    overlay = {"learner_concept_states", "learner_chat_errors", "learner_state_epoch", "learner_state_degraded", "learner_state_reason",
               "learner_state_latency_ms", "prerequisite_readiness", "prereq_reason", "prereq_ms"}
    assert {k: v for k, v in off.items() if k not in overlay} == {
        k: v for k, v in read.items() if k not in overlay}
    assert off["learner_concept_states"] == {}
    assert read["learner_concept_states"] == sample["learner_concept_states"]
    assert not arms["off"]["struggling_hint_present"] and arms["read"]["struggling_hint_present"]
    assert all(len(a["retrieved_context_hash"]) == 64 for a in arms.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected", [("position", "tie"), ("tie", "tie"), ("consistent", "on")])
async def test_judge_is_blind_swapped_and_disagreement_is_tie(sample, mode, expected):
    from eval_concept_cards import first_order_on_first
    first = first_order_on_first(42, sample["id"])
    winners = ["A", "B"] if first else ["B", "A"]
    if mode == "position":
        winners = ["A", "A"]
    elif mode == "tie":
        winners = ["tie", "tie"]
    seen = []

    async def chat(messages, kind):
        assert kind == "judge"
        seen.append(messages[0]["content"])
        return json.dumps({"winner": winners[len(seen) - 1], "reason": "r"})

    result = await ev.judge_pair(sample, "reply one", "reply two", chat, prompt_builder=ev.judge_prompt)
    assert result["outcome"] == expected
    assert (seen[0].index("reply two") < seen[0].index("reply one")) == first
    assert (seen[1].index("reply two") < seen[1].index("reply one")) != first
    for prompt in seen:
        assert "[A]" in prompt and "[B]" in prompt
        assert "LEARNER_STATE_MODE" not in prompt and "overlay" not in prompt.lower()
        assert "OFF" not in prompt and "READ" not in prompt
        assert "actual weakness" in prompt and "mastered material" in prompt


def report_row(outcome, changed=True, new_set=False):
    read_order = ["y", "x"] if changed else ["x", "y"]
    return {"status": "done", "outcome": outcome, "arms": {
        "off": {"retrieved_context_hash": "a", "messages": ["a"], "evidence_order": ["x", "y"]},
        "read": {"retrieved_context_hash": "b" if changed else "a", "messages": ["b"] if changed else ["a"],
                 "evidence_order": ["x", "z"] if new_set else read_order}}}


def test_report_separates_a_reordering_from_a_different_evidence_set():
    report = ev.build_report([report_row("tie")] * 2 + [report_row("tie", new_set=True)], {"seed": 42})

    assert (report["contexts_differ"], report["evidence_set_differs"], report["evidence_order_only"]) == (3, 1, 2)


def test_bootstrap_and_preregistered_pass_rule():
    assert ev.paired_bootstrap_ci([1.] * 30) == (1., 1., 1.)
    assert ev.paired_bootstrap_ci([-1.] * 30) == (-1., -1., -1.)
    assert ev.paired_bootstrap_ci([0.] * 30) == (0., 0., 0.)
    rows = [report_row("on")] * 30
    report = ev.build_report(rows, {"seed": 42})
    assert report["data_source"] == "synthetic" and report["ci95"] == [1., 1.]
    assert report["pass"] is True and report["contexts_differ_share"] == 1.
    assert report["bootstrap_resamples"] == 10_000 and report["seeds"]["bootstrap"] == 42
    assert ev.build_report([report_row("off")] * 30, {"seed": 42})["pass"] is False
    assert ev.build_report(rows[:29], {"seed": 42})["pass"] is None
    assert ev.build_report(rows, {"seed": 42}, stopped="quota")["pass"] is None
    unchanged = ev.build_report([report_row("tie", False)] * 30, {"seed": 42})
    assert unchanged["contexts_differ_share"] == 0 and "not evidence" in unchanged["overlay_note"]
    with mock.patch.object(ev, "paired_bootstrap_ci", autospec=True, return_value=(0., -.05, .1)):
        assert ev.build_report(rows, {"seed": 42})["pass"] is False
    with mock.patch.object(ev, "paired_bootstrap_ci", autospec=True, return_value=(0., -.049, .1)):
        assert ev.build_report(rows, {"seed": 42})["pass"] is True


@pytest.mark.asyncio
async def test_dry_run_retrieves_without_llm(tmp_path, capsys):
    output = tmp_path / "results.jsonl"
    with mock.patch.object(ev.GroqClient, "chat", autospec=True, side_effect=AssertionError("LLM forbidden")) as llm:
        code = await ev.main(["--learners", "1", "--output", str(output)])
    llm.assert_not_called()
    assert code == 2
    rows = ev.read_rows(output)
    assert len(rows) == 3 and all(set(r["arms"]) == {"off", "read"} for r in rows)
    assert all(a["reply"] is None for r in rows for a in r["arms"].values())
    report = json.loads(output.with_suffix(".report.json").read_text())
    assert report["dry_run"] and report["tokens_used_this_invocation"] == 0 and report["estimated_tokens"] > 0
    assert "dry-run" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_budget_stop_keeps_partial_answer_and_resume_reuses_it(tmp_path):
    output = tmp_path / "results.jsonl"
    count = 0

    async def stop_second(client, messages, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise ev.BudgetExhausted("Groq daily quota exhausted")
        client.budget.add(10)
        return "saved first answer"

    args = ["--run", "--learners", "1", "--output", str(output)]
    with mock.patch.object(ev.GroqClient, "chat", autospec=True, side_effect=stop_second):
        assert await ev.main(args) == 2
    rows = ev.read_rows(output)
    assert rows[0]["arms"]["off"]["reply"] == "saved first answer"
    assert rows[0]["arms"]["read"]["reply"] is None
    report = json.loads(output.with_suffix(".report.json").read_text())
    assert report["result"] == "inconclusive" and report["stopped"] == "Groq daily quota exhausted"
    assert report["tokens_used_this_invocation"] == 10

    async def finish(client, messages, **kwargs):
        assert kwargs["seed"] == 42 and kwargs["reasoning"] == "none"
        client.budget.add(10)
        return json.dumps({"winner": "tie", "reason": "same"}) if kwargs["json_mode"] else "new answer"

    with mock.patch.object(ev.GroqClient, "chat", autospec=True, side_effect=finish) as llm:
        assert await ev.main(args + ["--resume"]) == 2
    assert llm.await_count == 11
    resumed = ev.read_rows(output)
    assert all(r["status"] == "done" for r in resumed)
    assert resumed[0]["arms"]["off"]["reply"] == "saved first answer"


@pytest.mark.asyncio
async def test_token_cap_stops_before_provider_and_preserves_resumable_file(tmp_path):
    output = tmp_path / "results.jsonl"
    with mock.patch.object(ev.GroqClient, "chat", autospec=True,
                           side_effect=AssertionError("budget must stop before provider")) as llm:
        code = await ev.main(["--run", "--learners", "1", "--max-tokens-total", "1", "--output", str(output)])
    assert code == 2 and output.exists()
    llm.assert_not_called()
    report = json.loads(output.with_suffix(".report.json").read_text())
    assert report["stopped"] and report["tokens_used_this_invocation"] == 0
