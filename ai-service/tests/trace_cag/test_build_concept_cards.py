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
        "examples": examples if examples is not None else [{"text": "I walked.", "evidence_id": "c:a"}],
        "quiz": {"q": "Past of walk?", "answer": answer},
    })


class FakeLlm:
    def __init__(self, gen: str | None, blind: str | None) -> None:
        self.gen, self.blind, self.calls = gen, blind, []

    async def __call__(self, messages, json_mode):
        self.calls.append(json_mode)
        return self.gen if json_mode else self.blind


@pytest.mark.asyncio
async def test_blind_match_verifies_and_mismatch_rejects():
    ok = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "It is walked."), "kg_v1")
    assert ok["status"] == "verified" and ok["quality"]["blind_match"] and ok["evidence_ids"] == ["c:a"]
    assert ok["dependencies"][0] == "kg:tracecag:main@kg_v1"
    bad = await bcc.build_card(SPEC, EVIDENCE, FakeLlm(_gen(), "no idea"), "kg_v1")
    assert bad["status"] == "rejected"


@pytest.mark.asyncio
async def test_example_without_evidence_is_rejected_before_the_blind_pass():
    llm = FakeLlm(_gen([{"text": "x", "evidence_id": "c:zzz"}]), "walked")
    doc = await bcc.build_card(SPEC, EVIDENCE, llm, "kg_v1")
    assert doc["status"] == "rejected" and not doc["quality"]["evidence_supported"]
    assert llm.calls == [True]


@pytest.mark.asyncio
async def test_unparseable_generation_is_rejected():
    doc = await bcc.build_card(SPEC, EVIDENCE, FakeLlm("not json", None), "kg_v1")
    assert doc["status"] == "rejected"


@pytest.mark.asyncio
async def test_dry_run_calls_no_llm_and_no_store(capsys):
    fake_kg = mock.Mock(get_kg_content_version=mock.Mock(return_value="kg_v1"))
    with mock.patch("api.services.kg_service_v3.get_kg_service", autospec=True, return_value=fake_kg), \
         mock.patch.object(bcc, "_real_llm", autospec=True) as real, \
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
