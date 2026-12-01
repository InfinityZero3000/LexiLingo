"""Concept-card builder: dry-run is offline, the blind pass and evidence gate decide status."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import build_concept_cards as bcc  # noqa: E402

SPEC = {"concept_id": "c:a", "level": "B1", "band": "new", "lang": "vi", "key": "k1"}
EVIDENCE = [{"id": "c:a", "text": "Past simple: finished"}, {"id": "c:b", "text": "Present perfect: result"}]


def _gen(examples=None, answer="walked") -> str:
    return json.dumps({
        "body": "Use it for finished actions.",
        "vi_note": "Nguoi Viet hay quen -ed.",
        "rule": "verb + ed",
        "examples": examples if examples is not None else [{"text": "I walked.", "evidence_id": "c:a"}],
        "common_errors": ["I go yesterday"],
        "quiz": {"q": "Past of walk?", "answer": answer},
    })


def _rubric(**bad: str) -> str:
    return json.dumps({"criteria": {
        n: ({"ok": False, "issue": bad[n]} if n in bad else {"ok": True, "issue": ""})
        for n in ("factual", "quiz", "band", "level", "personal_data")
    }})


RUBRIC_OK = _rubric()
RUBRIC_BAD = _rubric(factual="invents a rule")


class FakeLlm:
    def __init__(self, gen: str | None, blind: str | None, rubric: str | None = RUBRIC_OK) -> None:
        self.by_kind = {"gen": gen, "blind": blind, "rubric": rubric}
        self.calls: list[str] = []

    async def __call__(self, messages, kind):
        self.calls.append(kind)
        return self.by_kind[kind]


@pytest.mark.asyncio
async def test_all_three_gates_must_pass_to_verify():
    ok = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "It is walked."), "kg_v1")
    assert ok["status"] == "verified" and ok["quality"]["blind_match"] and ok["quality"]["rubric_pass"]
    assert ok["evidence_ids"] == ["c:a"] and ok["rule"] == "verb + ed" and ok["common_errors"] == ["I go yesterday"]
    assert ok["dependencies"][0] == "kg:tracecag:main@kg_v1"
    blind = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "no idea"), "kg_v1", max_attempts=1)
    assert blind["status"] == "rejected" and blind["quality"]["reject_reason"] == "blind_mismatch"
    rubric = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "walked", RUBRIC_BAD), "kg_v1", max_attempts=1)
    assert rubric["status"] == "rejected" and rubric["quality"]["reject_reason"] == "rubric"
    assert rubric["quality"]["rubric_issues"] == ["factual: invents a rule"]
    garbled = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "walked", "not json"), "kg_v1", max_attempts=1)
    assert garbled["status"] == "rejected"


@pytest.mark.asyncio
async def test_vi_note_only_for_a1_a2_vietnamese():
    b1 = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "walked"), "kg_v1")
    assert b1["vi_note"] == ""
    a1 = await bcc.build_card({**SPEC, "level": "A1"}, EVIDENCE, FakeLlm(_gen(), "walked"), "kg_v1")
    assert a1["vi_note"].startswith("Nguoi")


@pytest.mark.asyncio
async def test_example_without_evidence_is_rejected_before_the_blind_pass():
    llm = FakeLlm(_gen([{"text": "x", "evidence_id": "c:zzz"}]), "walked")
    doc = await bcc.build_card(SPEC, EVIDENCE, llm, "kg_v1", max_attempts=1)
    assert doc["status"] == "rejected" and not doc["quality"]["evidence_supported"]
    assert doc["quality"]["reject_reason"] == "evidence" and llm.calls == ["gen"]


@pytest.mark.asyncio
async def test_unparseable_generation_is_rejected():
    llm = FakeLlm("not json", None)
    doc = await bcc.build_card(SPEC, EVIDENCE, llm, "kg_v1", max_attempts=1)
    assert doc["status"] == "rejected" and doc["quality"]["reject_reason"] == "unparseable_or_incomplete"
    assert llm.calls == ["gen", "gen"]


@pytest.mark.asyncio
async def test_dry_run_calls_no_llm_and_no_store(capsys):
    fake_kg = mock.Mock(get_kg_content_version=mock.Mock(return_value="kg_v1"))
    with mock.patch("api.services.kg_service_v3.get_kg_service", autospec=True, return_value=fake_kg), \
         mock.patch.object(bcc, "make_llm", autospec=True) as real, \
         mock.patch("api.core.database.MongoDBManager.connect", autospec=True) as connect:
        code = await bcc.main(["--concepts", "c:a,c:b", "--levels", "B1", "--bands", "new,mastered"])
    assert code == 0
    real.assert_not_called()
    connect.assert_not_called()
    out = capsys.readouterr().out
    assert "cards=4" in out and "dry-run" in out


def test_plan_keys_depend_on_kg_version():
    a = bcc.plan(["c:a"], ["B1"], ["new"], "vi", "kg_v1")[0]["key"]
    b = bcc.plan(["c:a"], ["B1"], ["new"], "vi", "kg_v2")[0]["key"]
    assert a != b


@pytest.mark.asyncio
async def test_approve_only_from_verified():
    coll = mock.Mock()
    coll.update_one = mock.AsyncMock(return_value=mock.Mock(modified_count=1))
    assert await bcc.set_status("k", "approved", "me", coll)
    assert coll.update_one.call_args.args[0]["status"]["$in"] == ["verified"]


def test_closed_concepts_default_is_the_non_none_diagnosis_labels():
    from api.services.trace_cag.nodes_v2 import DIAGNOSIS_LABELS

    got = bcc.resolve_concepts("closed")
    assert got == sorted(v for v in DIAGNOSIS_LABELS.values() if v) and len(got) == 20
    assert bcc.resolve_concepts("c:a, c:b") == ["c:a", "c:b"]
    assert bcc._args([]).levels == "A1,A2,B1,B2" and bcc._args([]).lang == "vi"
    assert len(bcc.plan(got, ["A1", "A2", "B1", "B2"], list(bcc.BANDS), "vi", "kg")) == 240


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def __aiter__(self):
        async def gen():
            for r in self.rows:
                yield r
        return gen()


def _write_args(extra=()):
    return bcc._args(["--concepts", "c:a,c:b", "--levels", "B1", "--bands", "new", "--write", *extra])


async def _run_write(args, llm, existing=()):
    coll = mock.Mock()
    coll.find = mock.Mock(return_value=_Cursor([{"_id": k, "status": st} for k, st in existing]))
    coll.replace_one = mock.AsyncMock()
    mgr = mock.Mock(db={bcc.COLLECTION: coll}, connect=mock.AsyncMock(), disconnect=mock.AsyncMock())
    kg = mock.Mock()
    with mock.patch("api.core.database.mongodb_manager", mgr), \
         mock.patch.object(bcc, "_expand", autospec=True, return_value=EVIDENCE):
        code = await bcc._write(args, kg, bcc.plan(["c:a", "c:b"], ["B1"], ["new"], "vi", "kg_v1"), "kg_v1", llm)
    return code, coll


@pytest.mark.asyncio
async def test_resume_skips_existing_and_approved_is_never_overwritten(capsys):
    keys = [s["key"] for s in bcc.plan(["c:a", "c:b"], ["B1"], ["new"], "vi", "kg_v1")]
    llm = FakeLlm(_gen(), "walked")
    code, coll = await _run_write(_write_args(["--resume"]), llm, [(keys[0], "rejected")])
    assert code == 0 and coll.replace_one.await_count == 1
    assert coll.replace_one.await_args.args[0]["_id"] == keys[1]
    llm2 = FakeLlm(_gen(), "walked")
    _, coll2 = await _run_write(_write_args(), llm2, [(keys[0], "approved"), (keys[1], "rejected")])
    assert coll2.replace_one.await_count == 1 and coll2.replace_one.await_args.args[0]["_id"] == keys[1]


@pytest.mark.asyncio
async def test_budget_stops_cleanly_and_keeps_finished_cards(capsys):
    from _card_common import BudgetExhausted

    calls = {"n": 0}

    async def llm(messages, kind):
        calls["n"] += 1
        if calls["n"] > 3:
            raise BudgetExhausted("token ceiling reached (1 >= 1)")
        return {"gen": _gen(), "blind": "walked", "rubric": RUBRIC_OK}[kind]

    code, coll = await _run_write(_write_args(), llm)
    out = capsys.readouterr().out
    assert code == 0 and coll.replace_one.await_count == 1
    assert "stopped cleanly" in out and "remaining=1" in out


@pytest.mark.asyncio
async def test_approve_file_only_counts_verified(tmp_path, capsys):
    f = tmp_path / "keys.txt"
    f.write_text("# header\nk1\n\nk2\n")
    coll = mock.Mock()
    coll.update_one = mock.AsyncMock(side_effect=[mock.Mock(modified_count=1), mock.Mock(modified_count=0)])
    mgr = mock.Mock(db={bcc.COLLECTION: coll}, connect=mock.AsyncMock(), disconnect=mock.AsyncMock())
    with mock.patch("api.core.database.mongodb_manager", mgr):
        code = await bcc.main(["--approve-file", str(f), "--reviewer", "opus-review"])
    assert code == 1 and "approved 1/2" in capsys.readouterr().out
    assert coll.update_one.await_args_list[0].args[1]["$set"]["quality.reviewer"] == "opus-review"


@pytest.mark.asyncio
async def test_reject_records_reason():
    coll = mock.Mock()
    coll.update_one = mock.AsyncMock(return_value=mock.Mock(modified_count=1))
    assert await bcc.set_status("k", "rejected", "me", coll, "wrong rule")
    assert coll.update_one.await_args.args[1]["$set"]["quality.reject_reason"] == "wrong rule"


def test_kuzu_copy_carries_wal_and_fingerprint_and_repoints(tmp_path, monkeypatch):
    import hashlib

    import _card_common as common
    from api.core.config import settings

    src = tmp_path / "kuzu_runtime.db"
    src.write_bytes(b"db")
    (tmp_path / "kuzu_runtime.db.wal").write_bytes(b"wal")
    (tmp_path / "kuzu_runtime.db_synced_files.json").write_bytes(b'{"a": 1}')
    monkeypatch.setattr(settings, "KUZU_DB_PATH", str(src))
    monkeypatch.delenv("KUZU_DB_PATH", raising=False)
    tmp, dst = common.prepare_kuzu_copy(dest_root=str(tmp_path))
    try:
        assert Path(dst + ".wal").read_bytes() == b"wal"
        assert hashlib.sha256(Path(dst + "_synced_files.json").read_bytes()).digest() == hashlib.sha256(b'{"a": 1}').digest()
        assert settings.KUZU_DB_PATH == dst and dst != str(src)
    finally:
        monkeypatch.setattr(settings, "KUZU_DB_PATH", str(src))


@pytest.mark.asyncio
async def test_groq_client_counts_real_usage_stops_on_daily_limit_and_ceiling():
    import _card_common as common

    def resp(status, body, text=""):
        return mock.Mock(status_code=status, text=text, headers={}, extensions={},
                         json=mock.Mock(return_value=body))

    ok = resp(200, {"usage": {"total_tokens": 700, "prompt_tokens": 600, "completion_tokens": 100},
                    "choices": [{"message": {"content": " hi "}}]})
    daily = resp(429, {}, "Rate limit reached: tokens per day (TPD)")
    with mock.patch("api.core.groq_key_pool.get_available_groq_key", autospec=True, return_value="k"), \
         mock.patch("api.core.groq_key_pool.record_groq_key_usage", autospec=True), \
         mock.patch("api.core.groq_key_pool.resolve_groq_model", autospec=True, return_value="qwen/x"), \
         mock.patch("api.services.trace_cag.llm_client._throttled_post_json", autospec=True,
                    side_effect=[ok, ok, daily]) as post:
        budget = common.TokenBudget(1000)
        client = common.GroqClient(budget)
        assert await client.chat([{"role": "user", "content": "x"}], max_tokens=10, reasoning="low") == "hi"
        assert post.await_args.kwargs["payload"]["reasoning_effort"] == "low"
        assert budget.used == 700 and client.last_usage["prompt_tokens"] == 600
        await client.chat([{"role": "user", "content": "x"}], max_tokens=10)
        with pytest.raises(common.BudgetExhausted, match="ceiling"):
            await client.chat([{"role": "user", "content": "x"}], max_tokens=10)
        free = common.GroqClient(common.TokenBudget(0))
        with pytest.raises(common.BudgetExhausted, match="daily"):
            await free.chat([{"role": "user", "content": "x"}], max_tokens=10)


def test_level_is_blocking_only_at_a1_a2_and_terms_are_fine_at_b1():
    level_bad = json.loads(_rubric(level='uses "countable noun"'))
    assert bcc.judge_verdict(level_bad, "B1")[0] is True
    assert bcc.judge_verdict(level_bad, "B2")[0] is True
    ok, oks, issues = bcc.judge_verdict(level_bad, "A1")
    assert ok is False and issues == ['level: uses "countable noun"'] and oks["level"] is False
    for crit in ("factual", "quiz", "personal_data", "band"):
        assert bcc.judge_verdict(json.loads(_rubric(**{crit: "x"})), "B2")[0] is False
    assert bcc.judge_verdict(json.loads(RUBRIC_OK), "A1")[0] is True
    assert bcc.judge_verdict({"pass": True}, "B1")[0] is False
    assert bcc.judge_verdict({"criteria": {"factual": {"ok": True}}}, "B1")[0] is False


def test_rubric_prompt_allows_grammar_terms_and_asks_for_one_shot_judgements():
    doc = {"concept_id": "c:a", "level": "B1", "band": "mastered", "body": "b"}
    prompt = bcc._rubric_prompt(doc)
    assert "countable" in prompt and "ALLOWED at B1 and B2" in prompt and "at most one sentence" in prompt
    gen = bcc._generation_prompt({**SPEC, "level": "A1", "band": "mastered"}, EVIDENCE, True, ["factual: x"])
    assert "12 words" in gen and "Do not restate" in gen and "always" in gen and "Fix these problems: factual: x" in gen


class ScriptedLlm:
    def __init__(self, gens, rubrics, blind="walked"):
        self.gens, self.rubrics, self.blind = list(gens), list(rubrics), blind
        self.calls: list[str] = []
        self.prompts: list[str] = []

    async def __call__(self, messages, kind):
        self.calls.append(kind)
        if kind == "gen":
            self.prompts.append(messages[0]["content"])
            return self.gens.pop(0)
        return self.blind if kind == "blind" else self.rubrics.pop(0)


@pytest.mark.asyncio
async def test_repair_feeds_the_issues_back_and_stops_when_it_verifies():
    llm = ScriptedLlm([_gen(), _gen()], [RUBRIC_BAD, RUBRIC_OK])
    doc = await bcc.build_card(SPEC, EVIDENCE, llm, "kg_v1")
    assert doc["status"] == "verified" and doc["attempts"] == 2
    assert "Fix these problems: factual: invents a rule" in llm.prompts[1] and "Fix these" not in llm.prompts[0]


@pytest.mark.asyncio
async def test_repair_gives_up_after_three_attempts_and_budget_counts_every_call():
    from _card_common import TokenBudget

    budget = TokenBudget(0)

    async def counted(messages, kind):
        budget.add(100)
        return await inner(messages, kind)

    inner = ScriptedLlm([_gen()] * 3, [RUBRIC_BAD] * 3)
    doc = await bcc.build_card(SPEC, EVIDENCE, counted, "kg_v1")
    assert doc["status"] == "rejected" and doc["attempts"] == 3 and doc["quality"]["reject_reason"] == "rubric"
    assert inner.calls.count("gen") == 3 and budget.calls == 9


@pytest.mark.asyncio
async def test_parse_failure_retries_once_with_json_only_and_blind_mismatch_is_repaired():
    llm = ScriptedLlm(["oops", _gen()], [RUBRIC_OK])
    doc = await bcc.build_card(SPEC, EVIDENCE, llm, "kg_v1")
    assert doc["status"] == "verified" and doc["attempts"] == 1 and llm.calls[:2] == ["gen", "gen"]
    llm2 = ScriptedLlm([_gen(), _gen()], [RUBRIC_OK])
    llm2.blind = "nope"
    d2 = await bcc.build_card(SPEC, EVIDENCE, llm2, "kg_v1", max_attempts=2)
    assert d2["attempts"] == 2 and d2["quality"]["reject_reason"] == "blind_mismatch"
    assert "different answer" in llm2.prompts[1]


@pytest.mark.asyncio
async def test_retry_rejected_touches_only_rejected_and_reports_the_summary(capsys):
    specs = bcc.plan(["c:a", "c:b", "c:c", "c:d"], ["B1"], ["new"], "vi", "kg_v1")
    existing = [(specs[0]["key"], "rejected"), (specs[1]["key"], "verified"), (specs[2]["key"], "approved")]
    coll = mock.Mock()
    coll.find = mock.Mock(return_value=_Cursor([{"_id": k, "status": st} for k, st in existing]))
    coll.replace_one = mock.AsyncMock()
    mgr = mock.Mock(db={bcc.COLLECTION: coll}, connect=mock.AsyncMock(), disconnect=mock.AsyncMock())
    llm = ScriptedLlm([_gen()], [RUBRIC_OK])
    args = bcc._args(["--write", "--retry-rejected"])
    with mock.patch("api.core.database.mongodb_manager", mgr), \
         mock.patch.object(bcc, "_expand", autospec=True, return_value=EVIDENCE):
        await bcc._write(args, mock.Mock(), specs, "kg_v1", llm)
    assert [c.args[0]["_id"] for c in coll.replace_one.await_args_list] == [specs[0]["key"]]
    out = capsys.readouterr().out
    assert "built=1 verified=1 rejected=0" in out and "attempts={1: 1}" in out and "tokens_used=" in out
