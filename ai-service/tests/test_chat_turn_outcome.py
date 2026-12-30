"""A topic or plain chat turn ends the way Lexi's does: answered if at all possible, stored once, refunded once."""

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec

import httpx
import pytest
from fastapi import HTTPException

from api.core import quota_guard
from api.repositories.topic_chat_repository import TopicChatRepository
from api.routes import chat as chat_route
from api.routes import topic_chat as topic_route
from api.services import chat_turn
from api.services import topic_chat_service as svc
from api.services.trace_cag import llm_client, nodes_v2

QUOTA_FIELDS = ("rpm_used", "rpm_limit", "rpd_used", "rpd_limit", "tpm_used", "tpm_limit", "tpd_used", "tpd_limit")
QUOTA = SimpleNamespace(**dict.fromkeys(QUOTA_FIELDS, 1))


def _state(**extra):
    return {
        "user_input": "hi", "learner_profile": {"level": "B1"}, "conversation_history": [],
        "diagnosis_errors": [], "diagnosis_confidence": 0.0, "retrieved_context": "", **extra,
    }


@pytest.fixture
def turn_env(monkeypatch):
    env = SimpleNamespace(
        refund=create_autospec(quota_guard.refund_daily_request),
        audit=AsyncMock(),
        prompts=[],
        tokens=["Hello ", "there."],
        info={"provider": "groq", "model": "m"},
        orchestrator=MagicMock(),
    )

    async def stream(**kwargs):
        env.prompts.append(kwargs["messages"])
        kwargs["provider_info"].update(env.info)
        for token in env.tokens:
            yield token

    monkeypatch.setattr(chat_turn, "refund_daily_request", env.refund)
    monkeypatch.setattr("api.core.audit_emitter.emit_ai_audit_event", env.audit)
    monkeypatch.setattr(topic_route, "emit_ai_audit_event", env.audit)
    monkeypatch.setattr(svc, "build_topic_learner_profile", AsyncMock(return_value={"level": "B1"}))
    monkeypatch.setattr("api.services.trace_cag.nodes_v2.stream_llm_tokens", stream)
    monkeypatch.setattr("api.services.orchestrator.get_orchestrator", AsyncMock(return_value=env.orchestrator))
    env.orchestrator.pipeline.analyze_for_streaming = AsyncMock(return_value=_state())
    return env


def _repo(**insert):
    repo = create_autospec(TopicChatRepository, instance=True)
    repo.insert_messages_bulk = AsyncMock(**insert)
    return repo


def _stream(repo, **extra):
    return svc.stream_tracecag_topic_message(**{
        "message": "hi", "session_id": "s", "user_id": "u", "difficulty_level": "B1",
        "conversation_history": [{"role": "user", "content": "My name is Lan."}], "kg_seeds": [],
        "topic_system_prompt": "You are Sarah, an airport agent.", "repo": repo, "quota": QUOTA,
        "start_time": time.time(), "request_id": "r", **extra,
    })


def _parse(event):
    name, data = event.strip().split("\n")
    return name.removeprefix("event: "), json.loads(data.removeprefix("data: "))


async def _slow(**_):
    await asyncio.sleep(5)


@pytest.mark.asyncio
async def test_a_topic_reply_is_written_when_preparation_times_out(turn_env):
    turn_env.orchestrator.pipeline.analyze_for_streaming = _slow
    repo = _repo()
    events = [_parse(e) async for e in _stream(repo, primary_timeout=0.05, retry_timeout=0.05)]
    name, done = events[-1]
    assert name == "done" and done["ai_response"] == "Hello there."
    assert done["llm_metadata"]["retry_mode"] == "graphless"
    prompt = json.dumps(turn_env.prompts[0])
    assert "You are Sarah" in prompt and "My name is Lan." in prompt
    turn_env.refund.assert_not_awaited()
    assert turn_env.audit.await_args.args[0]["status"] == "success"


@pytest.mark.asyncio
async def test_a_topic_apology_is_refunded_once_and_audited_as_degraded(turn_env):
    turn_env.tokens = []
    events = [_parse(e) async for e in _stream(_repo())]
    assert events[-1][1]["ai_response"] == svc.SAFE_FIXED_RESPONSE
    assert events[-1][1]["llm_metadata"]["retry_after"] == chat_turn.BUSY_RETRY_AFTER_SECONDS
    turn_env.refund.assert_awaited_once()
    assert turn_env.audit.await_args.args[0]["status"] == "degraded"


@pytest.mark.asyncio
async def test_a_topic_turn_that_ends_in_an_error_is_refunded_once(turn_env, monkeypatch):
    monkeypatch.setattr("api.services.orchestrator.get_orchestrator", AsyncMock(side_effect=RuntimeError("cold")))
    events = [_parse(e) async for e in _stream(_repo())]
    assert events[-1][0] == "error"
    turn_env.refund.assert_awaited_once()
    assert turn_env.audit.await_args.args[0]["status"] == "degraded"


@pytest.mark.asyncio
async def test_a_topic_reply_is_stored_when_the_client_leaves_mid_reply(turn_env):
    repo = _repo()
    stream = _stream(repo)
    async for event in stream:
        if event.startswith("event: chunk"):
            break
    await stream.aclose()
    await asyncio.sleep(0.01)
    repo.insert_messages_bulk.assert_awaited_once()
    assert repo.insert_messages_bulk.await_args.args[0][1]["content"] == "Hello there."


@pytest.mark.asyncio
async def test_a_topic_save_that_fails_ends_the_stream_with_an_error_event(turn_env):
    events = [_parse(e) async for e in _stream(_repo(side_effect=RuntimeError("mongo down")))]
    assert [name for name, _ in events][-2:] == ["chunk", "error"]
    assert turn_env.audit.await_args.args[0]["status"] == "degraded"


@pytest.mark.asyncio
async def test_a_cut_off_topic_reply_is_marked_truncated(turn_env):
    turn_env.info = {**turn_env.info, "truncated": True}
    repo = _repo()
    events = [_parse(e) async for e in _stream(repo)]
    assert events[-1][1]["llm_metadata"]["truncated"] is True
    assert repo.insert_messages_bulk.await_args.args[0][1]["truncated"] is True


# ─── JSON topic route ────────────────────────────────────────────────────────


async def _send_topic(turn_env, monkeypatch, repo):
    repo.get_history.return_value = []
    session = {"session_type": "topic_based", "user_id": "u", "suggested_prompts": []}
    monkeypatch.setattr(topic_route, "TopicChatRepository", lambda _db: repo)
    monkeypatch.setattr(topic_route, "_ensure_topic_session_owner", AsyncMock(return_value=session))
    monkeypatch.setattr(topic_route, "enforce_llm_quota",
                        create_autospec(quota_guard.enforce_llm_quota, return_value=QUOTA))
    monkeypatch.setattr(topic_route, "resolve_kg_seeds", AsyncMock(return_value=[]))
    return await topic_route.send_topic_message(
        request_context=SimpleNamespace(headers={}), session_id="s",
        request=topic_route.TopicChatRequest(session_id="s", user_id="u", message="hi"),
        db=MagicMock(), redis_client=None, current_user=SimpleNamespace(user_id="u", roles=[]),
    )


@pytest.mark.asyncio
async def test_the_json_topic_route_replies_without_the_graph(turn_env, monkeypatch):
    turn_env.orchestrator.process = AsyncMock(side_effect=asyncio.TimeoutError())
    response = await _send_topic(turn_env, monkeypatch, _repo())
    assert response.ai_response == "Hello there."
    turn_env.refund.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_json_topic_route_refunds_an_apology_once(turn_env, monkeypatch):
    turn_env.orchestrator.process = AsyncMock(
        return_value={"tutor_response": "Later.", "metadata": {"models_used": ["safe_tutor_fallback"]}})
    response = await _send_topic(turn_env, monkeypatch, _repo())
    assert response.ai_response == svc.SAFE_FIXED_RESPONSE
    assert not turn_env.prompts, "no provider answered twice, so a third request is not made"
    turn_env.refund.assert_awaited_once()
    assert turn_env.audit.await_args.args[0]["status"] == "degraded"


@pytest.mark.asyncio
async def test_the_json_topic_route_refunds_a_reply_it_could_not_deliver(turn_env, monkeypatch):
    turn_env.orchestrator.process = AsyncMock(side_effect=asyncio.TimeoutError())
    with pytest.raises(HTTPException):
        await _send_topic(turn_env, monkeypatch, _repo(side_effect=RuntimeError("mongo down")))
    turn_env.refund.assert_awaited_once()


# ─── /chat/messages ──────────────────────────────────────────────────────────


async def _send_chat(turn_env, monkeypatch, *, insert=None):
    collection = MagicMock()
    collection.find_one = AsyncMock(return_value={"session_id": "s", "user_id": "u"})
    collection.insert_one = insert or AsyncMock()
    collection.update_one = AsyncMock()
    collection.find.return_value.sort.return_value.limit.return_value.to_list = AsyncMock(return_value=[])
    monkeypatch.setattr(chat_route, "enforce_llm_quota", create_autospec(quota_guard.enforce_llm_quota))
    monkeypatch.setattr("api.core.redis_client.RedisClient.get_instance", AsyncMock(side_effect=RuntimeError("off")))
    return await chat_route.send_message(
        chat_route.SendMessageRequest(session_id="s", user_id="u", message="hi"),
        db={"chat_messages": collection, "chat_sessions": collection},
        current_user=SimpleNamespace(user_id="u", roles=[]),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("process", [
    AsyncMock(side_effect=RuntimeError("graph down")),
    AsyncMock(return_value={"tutor_response": "Later.", "metadata": {"models_used": ["safe_tutor_fallback"]}}),
])
async def test_chat_messages_refunds_an_apology_once(turn_env, monkeypatch, process):
    turn_env.orchestrator.process = process
    response = await _send_chat(turn_env, monkeypatch)
    assert response.metadata["model_used"] == "trace-cag_safe_response"
    assert response.metadata["retry_after"] == chat_turn.BUSY_RETRY_AFTER_SECONDS
    turn_env.refund.assert_awaited_once()


@pytest.mark.asyncio
async def test_chat_messages_charges_an_answer_and_refunds_a_failure(turn_env, monkeypatch):
    turn_env.orchestrator.process = AsyncMock(
        return_value={"tutor_response": "Hi!", "metadata": {"models_used": ["groq/m"]}})
    assert (await _send_chat(turn_env, monkeypatch)).response == "Hi!"
    turn_env.refund.assert_not_awaited()
    with pytest.raises(HTTPException):
        await _send_chat(turn_env, monkeypatch, insert=AsyncMock(side_effect=RuntimeError("mongo down")))
    turn_env.refund.assert_awaited_once()


# ─── diagnosis ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_diagnosis_gives_up_on_a_long_provider_queue(monkeypatch):
    monkeypatch.setattr(nodes_v2, "get_gateway", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(nodes_v2, "_has_local_chat", lambda _gateway: False)
    monkeypatch.setattr("api.core.groq_key_pool.get_available_groq_key", AsyncMock(return_value="key-1"))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(return_value=None))
    monkeypatch.setattr(llm_client, "_token_window_wait", lambda *_: 60.0)
    client = create_autospec(httpx.AsyncClient, instance=True)
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _provider: client)
    result = await asyncio.wait_for(
        nodes_v2.diagnose_node({"user_input": "hi", "learner_profile": {}, "diagnosis_policy": "llm"}), timeout=2)
    assert result["diagnosis_graded"] is False and result["diagnosis_confidence"] == 0.0
    client.post.assert_not_awaited()
