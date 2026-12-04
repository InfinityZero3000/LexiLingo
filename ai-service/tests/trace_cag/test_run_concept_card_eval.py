"""RQ6 runner tests without provider calls or databases."""
import hashlib
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import run_concept_card_eval as runner
from api.services.trace_cag.concept_cards import CARD_POLICY_VERSION, card_key
from eval_concept_cards import first_order_on_first


@pytest.fixture(autouse=True)
def restore_process_environment():
    with mock.patch.dict(os.environ, dict(os.environ), clear=True):
        yield


@pytest.fixture
def snapshot(tmp_path):
    root = tmp_path / "run with spaces"
    (root / "kg").mkdir(parents=True)
    (root / "eval_cards").mkdir()
    kg = root / "kg/kuzu_runtime.db"
    kg.write_bytes(b"not opened by preflight")
    sidecar = Path(str(kg) + "_synced_files.json")
    sidecar.write_text('{"source.json":"abc"}')
    version = "kg_content_v" + hashlib.sha256(sidecar.read_bytes()).hexdigest()[:16]
    card = dict(concept_id="concept:grammar.past_simple", level="A1", lang="vi", band="new",
                kg_version=version, policy_version=CARD_POLICY_VERSION, status="approved", body="body")
    card["_id"] = card_key(card["concept_id"], "A1", "vi", "new", version, CARD_POLICY_VERSION)
    cards = root / "approved_cards.jsonl"
    cards.write_text(json.dumps(card) + "\n")
    sample = dict(id="s1", level="A1", band="new", kind="error", text="I go yesterday")
    (root / "eval_cards/samples.jsonl").write_text(json.dumps(sample) + "\n")
    row = {k: sample[k] for k in ["id", "level", "band", "kind"]}
    row.update(status="done", card_key=card["_id"], concept_id=card["concept_id"], concept_source="root_cause",
               outcome="on", on_first_in_pass1=first_order_on_first(42, "s1"), prompt_tokens_off=10, prompt_tokens_on=12)
    (root / "eval_cards/results.jsonl").write_text(json.dumps(row) + "\n")
    return root, cards, kg, card, row


def test_dry_run_cannot_read_credentials_or_write(snapshot, monkeypatch, capsys):
    root, *_ = snapshot
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    monkeypatch.setattr(runner, "configure_credentials", mock.Mock(side_effect=AssertionError("credentials")))
    assert runner.main(["--run-dir", str(root)]) == 0
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    assert '"n_servable": 1' in capsys.readouterr().out


def test_report_only_is_incomplete_and_preserves_original(snapshot):
    root, *_ = snapshot
    original = root / "eval_cards/report.json"
    original.write_text('{"min_n":200}')
    assert runner.main(["--run-dir", str(root), "--report-only"]) == runner.INCOMPLETE
    assert original.read_text() == '{"min_n":200}'
    assert json.loads((root / "eval_cards/report.offline.json").read_text())["rq6_pass"] is False


@pytest.mark.parametrize("change", ["fingerprint", "policy", "duplicate", "unapproved", "judge_seed", "sample", "source"])
def test_incompatible_snapshot_prevents_execution(snapshot, change, monkeypatch, capsys):
    root, cards, kg, card, row = snapshot
    if change == "fingerprint": Path(str(kg) + "_synced_files.json").write_text('{"source":"different"}')
    elif change == "policy":
        card["policy_version"] = "future"
        cards.write_text(json.dumps(card) + "\n")
    elif change == "duplicate": cards.write_text((json.dumps(card) + "\n") * 2)
    elif change == "unapproved":
        card["status"] = "verified"
        cards.write_text(json.dumps(card) + "\n")
    else:
        if change == "judge_seed": row["on_first_in_pass1"] = not row["on_first_in_pass1"]
        if change == "sample": row["level"] = "B2"
        if change == "source": row["concept_source"] = "seed"
        (root / "eval_cards/results.jsonl").write_text(json.dumps(row) + "\n")
    monkeypatch.setattr(runner, "configure_credentials", mock.Mock(side_effect=AssertionError("credentials")))
    assert runner.main(["--run-dir", str(root), "--write", "--resume"]) == 2
    assert "preflight failed" in capsys.readouterr().err


@pytest.mark.parametrize("raw", ["", "key-a,,key-b", "key-a,key-a"])
def test_invalid_credentials_fail_without_logging_values(snapshot, monkeypatch, raw, capsys):
    root, *_ = snapshot
    monkeypatch.setenv("GROQ_API_KEYS", raw)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert runner.main(["--run-dir", str(root), "--write", "--resume"]) == 2
    assert "key-a" not in capsys.readouterr().err


def test_process_env_wins_and_file_cannot_import_store_config(tmp_path, monkeypatch):
    env = tmp_path / "private.env"
    env.write_text("GROQ_API_KEYS=file-key\nMONGODB_URI=mongodb://production\n")
    monkeypatch.setenv("GROQ_API_KEYS", "process-key-a,process-key-b")
    monkeypatch.setenv("MONGODB_URI", "mongodb://test")
    assert runner.configure_credentials(env) == 2
    assert os.environ["MONGODB_URI"] == "mongodb://127.0.0.1:1"
    assert os.environ["GROQ_API_KEYS"] == "process-key-a,process-key-b"


def test_singular_key_fills_missing_env(tmp_path, monkeypatch):
    env = tmp_path / "private.env"
    env.write_text("GROQ_API_KEY=file-key\n")
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert runner.configure_credentials(env) == 1


def test_store_isolation():
    with mock.patch.dict(os.environ, {"MONGODB_URI": "mongodb://production", "REDIS_URL": "redis://production"}):
        runner.isolate_stores("/tmp/copied kg")
        assert os.environ["MONGODB_URI"] == "mongodb://127.0.0.1:1"
        assert os.environ["REDIS_URL"] == "redis://127.0.0.1:1/0"
        assert os.environ["TRACECAG_KG_SKIP_SYNC"] == "1"
        assert os.environ["KUZU_USER_MASTERY_WRITES_ENABLED"] == "false"


@pytest.mark.parametrize("exception", [RuntimeError, ValueError])
def test_caffeinate_cannot_mask_failure_or_expose_provider_secret(monkeypatch, capsys, exception):
    async def fail(_): raise exception("private-provider-secret")
    monkeypatch.setattr(runner, "run", fail)
    monkeypatch.setattr(runner.sys, "platform", "darwin")
    monkeypatch.setattr(runner.shutil, "which", lambda _: "/usr/bin/caffeinate")
    keeper = mock.Mock()
    monkeypatch.setattr(runner.subprocess, "Popen", mock.Mock(return_value=keeper))
    assert runner.main(["--run-dir", "/unused", "--write", "--keep-awake"]) == 1
    keeper.terminate.assert_called_once()
    keeper.wait.assert_called_once()
    assert "private-provider-secret" not in capsys.readouterr().err


def test_scheduling_requires_timezone():
    assert runner.parse_start_at("2026-12-05T00:05:00Z").utcoffset().total_seconds() == 0
    with pytest.raises(Exception, match="timezone"):
        runner.parse_start_at("2026-12-05T00:05:00")


def test_process_singular_key_takes_priority_over_file_plural(tmp_path, monkeypatch):
    env = tmp_path / "private.env"
    env.write_text("GROQ_API_KEYS=file-a,file-b\n")
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "process-key")
    assert runner.configure_credentials(env) == 1
    assert "GROQ_API_KEYS" not in os.environ


@pytest.mark.asyncio
async def test_snapshot_evaluator_does_not_connect_mongo(tmp_path, monkeypatch, snapshot):
    import types
    import eval_concept_cards as ev
    _, _, kg, card, _ = snapshot
    from api.core.config import settings
    monkeypatch.setattr(settings, "KUZU_DB_PATH", str(kg))
    mongo = mock.Mock()
    monkeypatch.setitem(sys.modules, "api.core.database", types.SimpleNamespace(mongodb_manager=mongo))
    monkeypatch.setitem(sys.modules, "api.services.kg_service_v3", types.SimpleNamespace(get_kg_service=mock.Mock(side_effect=AssertionError("unused"))))
    monkeypatch.setattr(ev, "run_rounds", mock.AsyncMock(return_value=0))
    monkeypatch.setattr(ev, "prime_question_mapper", mock.AsyncMock())
    assert await ev.main(["--write", "--concepts", "concept:grammar.past_simple", "--checkpoint", str(tmp_path / "checkpoint.jsonl"), "--report", str(tmp_path / "report.json")],
                         chat=mock.AsyncMock(), pipeline=mock.Mock(), fetch_card=mock.AsyncMock(), snapshot_kg_version=card["kg_version"], manage_mongodb=False) == 0
    mongo.connect.assert_not_called()
    mongo.disconnect.assert_not_called()


def test_fresh_process_isolates_settings_before_any_preflight_import(snapshot):
    import subprocess
    root, cards, kg, _, _ = snapshot
    program = """
import json,sys
from pathlib import Path
sys.path[:0]=[sys.argv[1],sys.argv[2]]
import run_concept_card_eval as runner
runner.inspect_snapshot(Path(sys.argv[3]),Path(sys.argv[4]),Path(sys.argv[5]))
from api.core.config import settings
print(json.dumps({"mongo":settings.MONGODB_URI,"redis_host":settings.REDIS_HOST,"redis_url":settings.REDIS_URL,"learner":settings.LEARNER_STATE_API_URL,"kg":settings.KUZU_DB_PATH,"gemini":settings.GEMINI_API_KEY,"ollama":settings.USE_OLLAMA,"custom":settings.AI_MODEL_API_URL}))
"""
    env = {**os.environ, "MONGODB_URI":"mongodb://sentinel-production", "REDIS_HOST":"sentinel-production",
           "REDIS_URL":"redis://sentinel-production", "LEARNER_STATE_API_URL":"https://sentinel-production",
           "KUZU_DB_PATH":str(kg), "GEMINI_API_KEY":"sentinel-production-key", "USE_OLLAMA":"true",
           "AI_MODEL_API_URL":"https://sentinel-production"}
    result = subprocess.run([sys.executable,"-c",program,str(runner.SERVICE_ROOT),str(runner.SERVICE_ROOT / "scripts"),str(root),str(cards),str(kg)],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout.splitlines()[-1])
    assert data["mongo"] == "mongodb://127.0.0.1:1"
    assert data["redis_host"] == "127.0.0.1" and data["redis_url"] == "redis://127.0.0.1:1/0"
    assert data["learner"] == "http://127.0.0.1:1"
    assert data["kg"] != str(kg) and "rq6-preflight" in data["kg"]
    assert data["gemini"] == "" and data["ollama"] is False and data["custom"] == ""


def test_fresh_process_execution_uses_disposable_kg_and_preserves_exit_code(snapshot):
    import subprocess
    root, _, kg, _, _ = snapshot
    program = """
import json,sys
from pathlib import Path
sys.path[:0]=[sys.argv[1],sys.argv[2]]
import run_concept_card_eval as runner
original=runner.inspect_snapshot
original_kg=Path(sys.argv[4])
def inspect(*args,**kwargs):
    data=original(*args,**kwargs)
    import eval_concept_cards as ev
    async def evaluate(*args,**kwargs):
        from api.core.config import settings
        copied=Path(settings.KUZU_DB_PATH)
        print(json.dumps({"copy_exists":copied.is_file(),"different_path":copied!=original_kg,"same_bytes":copied.read_bytes()==original_kg.read_bytes(),"mongo":settings.MONGODB_URI,"redis":settings.REDIS_HOST,"manage_mongodb":kwargs["manage_mongodb"]}))
        return 7
    ev.main=evaluate
    return data
runner.inspect_snapshot=inspect
runner.configure_credentials=lambda _:1
print(json.dumps({"exit":runner.main(["--run-dir",sys.argv[3],"--write","--resume"])}))
"""
    env = {**os.environ, "MONGODB_URI":"mongodb://sentinel-production", "REDIS_HOST":"sentinel-production", "KUZU_DB_PATH":str(kg)}
    result = subprocess.run([sys.executable,"-c",program,str(runner.SERVICE_ROOT),str(runner.SERVICE_ROOT / "scripts"),str(root),str(kg)],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stderr
    copy_state, exit_state = [json.loads(line) for line in result.stdout.splitlines()[-2:]]
    assert copy_state == {"copy_exists":True,"different_path":True,"same_bytes":True,"mongo":"mongodb://127.0.0.1:1","redis":"127.0.0.1","manage_mongodb":False}
    assert exit_state == {"exit":7}


@pytest.mark.asyncio
@pytest.mark.parametrize("status,category", [(400,"json_validate_failed"),(401,"invalid_api_key"),(500,"internal_error")])
async def test_provider_error_body_never_reaches_output(status, category, monkeypatch, capsys):
    import _card_common as common
    from api.core import groq_key_pool
    from api.services.trace_cag import llm_client
    sentinel = "sensitive-provider-response-sentinel"
    response = mock.Mock(status_code=status,text=f"{category}: {sentinel} https://private-request.example")
    post = mock.AsyncMock(return_value=response)
    monkeypatch.setattr(groq_key_pool,"get_available_groq_key",mock.AsyncMock(return_value="private-key-sentinel"))
    monkeypatch.setattr(llm_client,"_throttled_post_json",post)
    client = common.GroqClient(common.TokenBudget(1000))
    assert await client.chat([{"role":"user","content":"prompt"}],max_tokens=16) is None
    output = capsys.readouterr()
    combined = output.out + output.err
    assert f"groq HTTP {status}" in combined
    assert sentinel not in combined and "private-key-sentinel" not in combined
    assert "https://private-request.example" not in combined
    assert client._failures == (0 if category == "json_validate_failed" else 1)
    post.assert_awaited_once()
