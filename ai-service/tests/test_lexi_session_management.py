import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException
from starlette.requests import Request

from api.routes import lexi_chat as lexi_route
from api.services import lexi_chat_service as svc
from api.services import lexi_turn_store
from api.core.auth import AuthenticatedUser


def _llm_quota_mock(**kwargs):
    """enforce_llm_quota mocked with its real signature (autospec)."""
    from unittest.mock import create_autospec

    from api.core import quota_guard

    return create_autospec(quota_guard.enforce_llm_quota, **kwargs)


@pytest.fixture
def mock_store(monkeypatch):
    store = MagicMock()
    store.has_session = AsyncMock(return_value=False)
    store.get_messages = AsyncMock(return_value=[])
    store.set_session = AsyncMock()
    store.delete_messages = AsyncMock()
    store.append_message = AsyncMock()
    store.get_session = AsyncMock(return_value=None)
    store.delete_session = AsyncMock()
    store.init_messages = AsyncMock()
    monkeypatch.setattr(lexi_turn_store, "lexi_store", store)
    return store


@pytest.fixture
def mock_db():
    db = MagicMock()

    lexi_sessions = MagicMock()
    lexi_sessions.find_one = AsyncMock(return_value=None)
    lexi_sessions.update_one = AsyncMock()
    lexi_sessions.delete_one = AsyncMock()

    lexi_messages = MagicMock()
    lexi_messages.insert_many = AsyncMock()
    lexi_messages.delete_many = AsyncMock()

    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.to_list = AsyncMock(return_value=[])

    lexi_messages.find.return_value = cursor

    def get_collection(name):
        if name == "lexi_sessions":
            return lexi_sessions
        if name == "lexi_messages":
            return lexi_messages
        return AsyncMock()

    db.__getitem__.side_effect = get_collection
    return db


@pytest.mark.asyncio
async def test_list_lexi_sessions_returns_mongo_rows(mock_db):
    rows = [
        {
            "session_id": "s1",
            "user_id": "u1",
            "title": "Session 1",
            "created_at": "2026-04-14T00:00:00",
            "updated_at": "2026-04-14T00:05:00",
            "message_count": 4,
        },
        {
            "session_id": "s2",
            "user_id": "u1",
            "title": "Session 2",
            "created_at": "2026-04-14T01:00:00",
            "updated_at": "2026-04-14T01:10:00",
            "message_count": 7,
        },
    ]

    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.to_list = AsyncMock(return_value=rows)
    mock_db["lexi_sessions"].find.return_value = cursor

    result = await lexi_route.list_lexi_sessions(
        user_id="u1",
        db=mock_db,
        current_user=AuthenticatedUser(user_id="u1", claims={}),
    )

    assert result.success is True
    assert len(result.sessions) == 2
    assert result.sessions[0].session_id == "s1"
    assert result.sessions[1].message_count == 7


@pytest.mark.asyncio
async def test_rename_lexi_session_updates_db_and_cache(mock_db, mock_store):
    mock_db["lexi_sessions"].update_one.return_value = MagicMock(matched_count=1)
    mock_db["lexi_sessions"].find_one.return_value = {
        "session_id": "s1",
        "user_id": "u1",
        "title": "Old",
    }
    mock_store.get_session.return_value = {
        "session_id": "s1",
        "title": "Old",
        "updated_at": "2026-04-14T00:00:00",
    }

    req = lexi_route.LexiSessionRenameRequest(title="  New Title  ")
    result = await lexi_route.rename_lexi_session(
        session_id="s1",
        request=req,
        db=mock_db,
        current_user=AuthenticatedUser(user_id="u1", claims={}),
    )

    assert result["success"] is True
    assert result["title"] == "New Title"
    mock_db["lexi_sessions"].update_one.assert_awaited_once()
    mock_store.set_session.assert_awaited_once()


@pytest.mark.asyncio
async def test_rename_lexi_session_not_found_raises_404(mock_db, mock_store):
    mock_db["lexi_sessions"].update_one.return_value = MagicMock(matched_count=0)

    req = lexi_route.LexiSessionRenameRequest(title="X")
    with pytest.raises(HTTPException) as exc:
        await lexi_route.rename_lexi_session(
            session_id="missing",
            request=req,
            db=mock_db,
            current_user=AuthenticatedUser(user_id="u1", claims={}),
        )

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_messages_fallback_rehydrates_cache(mock_db, mock_store):
    mock_store.has_session.return_value = False

    mock_db["lexi_sessions"].find_one.return_value = {
        "session_id": "s1",
        "user_id": "u1",
        "created_at": "2026-04-14T00:00:00",
        "updated_at": "2026-04-14T00:10:00",
        "title": "Lexi Chat",
        "message_count": 2,
        "persona": "lexi",
    }

    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.to_list = AsyncMock(
        return_value=[
            {
                "id": "m1",
                "role": "user",
                "content": "hello",
                "timestamp": "2026-04-14T00:01:00",
            },
            {
                "id": "m2",
                "role": "assistant",
                "content": "hi",
                "timestamp": "2026-04-14T00:01:01",
            },
        ]
    )
    mock_db["lexi_messages"].find.return_value = cursor

    result = await lexi_route.get_lexi_messages(
        session_id="s1",
        db=mock_db,
        current_user=AuthenticatedUser(user_id="u1", claims={}),
        full=True,
    )

    assert result["success"] is True
    assert result["session_id"] == "s1"
    assert len(result["messages"]) == 2
    mock_store.set_session.assert_awaited_once()
    assert mock_store.append_message.await_count == 2


@pytest.mark.asyncio
async def test_delete_lexi_session_cleans_db_and_cache(mock_db, mock_store):
    mock_db["lexi_sessions"].find_one.return_value = {
        "session_id": "s1",
        "user_id": "u1",
    }
    result = await lexi_route.delete_lexi_session(
        session_id="s1",
        db=mock_db,
        current_user=AuthenticatedUser(user_id="u1", claims={}),
    )

    assert result["success"] is True
    mock_db["lexi_sessions"].delete_one.assert_awaited_once_with({"session_id": "s1"})
    mock_db["lexi_messages"].delete_many.assert_awaited_once_with({"session_id": "s1"})
    mock_store.delete_session.assert_awaited_once_with("s1")
    mock_store.delete_messages.assert_awaited_once_with("s1")


def test_sanitize_lexi_response_preserves_valid_bold_markdown():
    text = "Ah, a **wonderful** question!"
    sanitized = svc._sanitize_lexi_response(text)

    assert sanitized == text


def test_sanitize_lexi_response_fixes_misaligned_bold_markers():
    raw = (
        "1. Daily practice** (15 mins), **\n"
        "2. Focus on one skill at a time\n"
        "3. Keep **good** habits"
    )

    sanitized = svc._sanitize_lexi_response(raw)

    assert "Daily practice**" not in sanitized
    assert "(15 mins), **" not in sanitized
    assert "**good**" in sanitized
    assert sanitized.count("**") == 2


@pytest.mark.asyncio
async def test_lexi_stream_starts_before_session_store_finishes(
    mock_db,
    mock_store,
    monkeypatch,
):
    session_gate = asyncio.Event()

    async def _slow_set_session(*_args, **_kwargs):
        await session_gate.wait()

    mock_store.set_session.side_effect = _slow_set_session
    monkeypatch.setattr(
        lexi_route,
        "enforce_llm_quota",
        _llm_quota_mock(
            return_value=MagicMock(
                rpm_used=1,
                rpm_limit=30,
                rpd_used=1,
                rpd_limit=500,
            )
        ),
    )

    request_context = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/lexi/stream",
            "headers": [],
        }
    )
    response = await lexi_route.lexi_stream_chat(
        request_context=request_context,
        request=lexi_route.LexiChatRequest(
            user_id="u1",
            message="hello",
            enable_tts=False,
        ),
        db=mock_db,
        current_user=AuthenticatedUser(user_id="u1", claims={}),
    )

    first_chunk = await asyncio.wait_for(
        anext(response.body_iterator),
        timeout=0.1,
    )

    assert first_chunk == "event: thinking\ndata: {}\n\n"
    mock_store.set_session.assert_not_awaited()
    session_gate.set()
    await response.body_iterator.aclose()


@pytest.mark.asyncio
async def test_lexi_stream_cache_miss_updates_cache_and_ranker(
    mock_db,
    mock_store,
    monkeypatch,
):
    import api.core.audit_emitter as audit_mod
    import api.services.orchestrator as orch_mod
    import api.services.trace_cag.benchmark.ranking as ranking_mod
    from api.services.trace_cag import cache_store
    import api.services.trace_cag.nodes_v2 as nodes_mod
    import api.services.learner_observation_spool as spool_mod

    raw_state = {
        "user_input": "hello",
        "learner_profile": {"level": "B1"},
        "conversation_history": [],
        "diagnosis_errors": [],
        "diagnosis_intent": "correct",
        "retrieved_context": "ctx",
        "retrieval_trace": [{"item_id": "kg_1"}],
        "grammar_score": 0.8,
        "fluency_score": 0.8,
        "vocabulary_level": "B1",
        "cache_hit": False,
        "cache_policy": "on",
        "strategy": "praise",
    }

    pipeline = MagicMock()
    pipeline.analyze_for_streaming = AsyncMock(return_value=raw_state)
    monkeypatch.setattr(
        orch_mod,
        "get_orchestrator",
        AsyncMock(return_value=MagicMock(pipeline=pipeline)),
    )
    monkeypatch.setattr(nodes_mod, "build_generation_prompt", lambda _state: ("sys", []))

    async def _tokens(**_kwargs):
        yield "Hello"
        yield " there"

    monkeypatch.setattr(nodes_mod, "stream_llm_tokens", _tokens)
    write_cache = AsyncMock()
    update_ranker = MagicMock()
    monkeypatch.setattr(cache_store, "_write_cache_entry", write_cache)
    monkeypatch.setattr(ranking_mod, "_update_ranker_from_generation", update_ranker)
    monkeypatch.setattr(audit_mod, "emit_ai_audit_event", AsyncMock())
    terminal_order = []
    persisted = []

    async def _persist_before_terminal(**kwargs):
        persisted.append(kwargs)
        terminal_order.append("spool")
        return {
            "observation_count": 1,
            "observation_durability_degraded": False,
        }

    monkeypatch.setattr(spool_mod, "persist_trace_observations", _persist_before_terminal)

    quota = MagicMock(rpm_used=1, rpm_limit=30, rpd_used=1, rpd_limit=500)

    events = []
    async for event in svc.stream_lexi_chat(
        request=lexi_route.LexiChatRequest(
            user_id="u1",
            session_id="s1",
            message="hello",
            enable_tts=False,
        ),
        session_id="s1",
        prechecked_history=[],
        quota=quota,
        start_time=0.0,
        request_id="req-1",
        current_user=AuthenticatedUser(user_id="u1", claims={}),
        db=mock_db,
    ):
        events.append(event)
        if event.startswith("event: done"):
            terminal_order.append("done")

    assert any(event.startswith("event: done") for event in events)
    update_ranker.assert_called_once()
    write_cache.assert_awaited_once()
    assert write_cache.call_args.args[1] == "Hello there"
    assert terminal_order == ["spool", "done"]
    assert persisted[0]["learner_text"] == "hello"


@pytest.mark.asyncio
async def test_lexi_stream_provider_outage_safe_response_is_not_cached(
    mock_db,
    mock_store,
    monkeypatch,
):
    import api.core.audit_emitter as audit_mod
    import api.services.learner_observation_spool as spool_mod
    import api.services.orchestrator as orch_mod
    import api.services.trace_cag.benchmark.ranking as ranking_mod
    from api.services.trace_cag import cache_store
    import api.services.trace_cag.nodes_v2 as nodes_mod

    pipeline = MagicMock()
    pipeline.analyze_for_streaming = AsyncMock(
        return_value={
            "user_input": "hello",
            "learner_profile": {"level": "B1"},
            "conversation_history": [],
            "diagnosis_errors": [],
            "diagnosis_intent": "correct",
            "retrieved_context": "concept:benchmark.lobban secret context",
            "retrieval_trace": [],
            "grammar_score": 0.8,
            "fluency_score": 0.8,
            "vocabulary_level": "B1",
            "cache_hit": False,
            "cache_policy": "on",
            "strategy": "praise",
        }
    )
    monkeypatch.setattr(
        orch_mod,
        "get_orchestrator",
        AsyncMock(return_value=MagicMock(pipeline=pipeline)),
    )
    monkeypatch.setattr(nodes_mod, "build_generation_prompt", lambda _state: ("sys", []))

    async def _no_tokens(**_kwargs):
        if False:
            yield ""

    monkeypatch.setattr(nodes_mod, "stream_llm_tokens", _no_tokens)
    write_cache = AsyncMock()
    monkeypatch.setattr(cache_store, "_write_cache_entry", write_cache)
    monkeypatch.setattr(ranking_mod, "_update_ranker_from_generation", MagicMock())
    monkeypatch.setattr(audit_mod, "emit_ai_audit_event", AsyncMock())
    monkeypatch.setattr(
        spool_mod,
        "persist_trace_observations",
        AsyncMock(return_value={"observation_count": 0, "observation_durability_degraded": False}),
    )

    events = [
        event
        async for event in svc.stream_lexi_chat(
            request=lexi_route.LexiChatRequest(
                user_id="u1", session_id="s1", message="hello", enable_tts=False
            ),
            session_id="s1",
            prechecked_history=[],
            quota=MagicMock(rpm_used=1, rpm_limit=30, rpd_used=1, rpd_limit=500),
            start_time=0.0,
            request_id="req-1",
            current_user=AuthenticatedUser(user_id="u1", claims={}),
            db=mock_db,
        )
    ]

    rendered = "".join(events)
    assert svc.SAFE_FIXED_RESPONSE in rendered
    assert "concept:benchmark" not in rendered
    write_cache.assert_not_awaited()


async def _run_stream_with(raw_state, mock_db, monkeypatch, *, tokens=("Fresh", " answer")):
    import api.core.audit_emitter as audit_mod
    import api.services.learner_observation_spool as spool_mod
    import api.services.orchestrator as orch_mod
    import api.services.trace_cag.benchmark.ranking as ranking_mod
    from api.services.trace_cag import cache_store
    import api.services.trace_cag.nodes_v2 as nodes_mod

    pipeline = MagicMock()
    pipeline.analyze_for_streaming = AsyncMock(return_value=raw_state)
    monkeypatch.setattr(orch_mod, "get_orchestrator", AsyncMock(return_value=MagicMock(pipeline=pipeline)))
    monkeypatch.setattr(nodes_mod, "build_generation_prompt", lambda _state: ("sys", []))
    llm_calls = []

    async def _tokens(**kwargs):
        llm_calls.append(kwargs)
        for token in tokens:
            yield token

    monkeypatch.setattr(nodes_mod, "stream_llm_tokens", _tokens)
    write_cache = AsyncMock()
    monkeypatch.setattr(cache_store, "_write_cache_entry", write_cache)
    monkeypatch.setattr(ranking_mod, "_update_ranker_from_generation", MagicMock())
    monkeypatch.setattr(audit_mod, "emit_ai_audit_event", AsyncMock())
    monkeypatch.setattr(
        spool_mod,
        "persist_trace_observations",
        AsyncMock(return_value={"observation_count": 0, "observation_durability_degraded": False}),
    )
    events = [
        event
        async for event in svc.stream_lexi_chat(
            request=lexi_route.LexiChatRequest(user_id="u1", session_id="s1", message="um", enable_tts=False),
            session_id="s1",
            prechecked_history=[],
            quota=MagicMock(rpm_used=1, rpm_limit=30, rpd_used=1, rpd_limit=500),
            start_time=0.0,
            request_id="req-1",
            current_user=AuthenticatedUser(user_id="u1", claims={}),
            db=mock_db,
        )
    ]
    return "".join(events), llm_calls, write_cache


def _stream_state(**overrides):
    return {
        "user_input": "um",
        "learner_profile": {"level": "B1"},
        "conversation_history": [],
        "diagnosis_errors": [],
        "diagnosis_intent": "ask",
        "retrieved_context": "",
        "retrieval_trace": [],
        "grammar_score": 0.8,
        "fluency_score": 0.8,
        "vocabulary_level": "B1",
        "cache_hit": False,
        "cache_policy": "on",
        "strategy": "praise",
        **overrides,
    }


@pytest.mark.asyncio
async def test_lexi_stream_delivers_the_clarifying_question_without_calling_the_llm(
    mock_db,
    mock_store,
    monkeypatch,
):
    state = _stream_state(strategy="ask", tutor_response="Could you tell me what you need help with?")

    rendered, llm_calls, write_cache = await _run_stream_with(state, mock_db, monkeypatch)

    assert "Could" in rendered and "help" in rendered
    assert llm_calls == []
    write_cache.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("promoted, cached", [(False, False), (True, True)])
async def test_lexi_stream_caches_a_web_grounded_answer_only_once_promoted(
    mock_db,
    mock_store,
    monkeypatch,
    promoted,
    cached,
):
    import api.services.trace_cag.generate as generate_mod

    doc_service = MagicMock()
    doc_service.should_promote_to_cache.return_value = promoted
    monkeypatch.setattr(generate_mod, "get_doc_intel_service", lambda: doc_service)
    state = _stream_state(retrieval_trace=[{"item_id": "ext_chunk1", "title": "News"}])

    _, llm_calls, write_cache = await _run_stream_with(state, mock_db, monkeypatch)

    assert len(llm_calls) == 1
    assert write_cache.await_count == int(cached)
    doc_service.should_promote_to_cache.assert_called_once_with("chunk1")


@pytest.mark.asyncio
async def test_lexi_stream_buffers_and_sanitizes_concept_context_before_chunks(
    mock_db,
    mock_store,
    monkeypatch,
):
    import api.core.audit_emitter as audit_mod
    import api.services.learner_observation_spool as spool_mod
    import api.services.orchestrator as orch_mod
    import api.services.trace_cag.nodes_v2 as nodes_mod

    pipeline = MagicMock()
    pipeline.analyze_for_streaming = AsyncMock(
        return_value={
            "user_input": "hello",
            "learner_profile": {"level": "B1"},
            "conversation_history": [],
            "diagnosis_errors": [],
            "diagnosis_intent": "correct",
            "retrieved_context": "",
            "retrieval_trace": [],
            "grammar_score": 0.8,
            "fluency_score": 0.8,
            "vocabulary_level": "B1",
            "cache_hit": False,
            "cache_policy": "off",
        }
    )
    monkeypatch.setattr(
        orch_mod,
        "get_orchestrator",
        AsyncMock(return_value=MagicMock(pipeline=pipeline)),
    )
    monkeypatch.setattr(nodes_mod, "build_generation_prompt", lambda _state: ("sys", []))

    generation_complete = False

    async def _tokens(**_kwargs):
        nonlocal generation_complete
        yield "Concept (concept:benchmark.tell): Tell Concept "
        yield "(concept:benchmark.lobban): Lobban Concept"
        generation_complete = True

    monkeypatch.setattr(nodes_mod, "stream_llm_tokens", _tokens)
    monkeypatch.setattr(audit_mod, "emit_ai_audit_event", AsyncMock())
    monkeypatch.setattr(
        spool_mod,
        "persist_trace_observations",
        AsyncMock(return_value={"observation_count": 0, "observation_durability_degraded": False}),
    )

    events = []
    async for event in svc.stream_lexi_chat(
            request=lexi_route.LexiChatRequest(
                user_id="u1", session_id="s1", message="hello", enable_tts=False
            ),
            session_id="s1",
            prechecked_history=[],
            quota=MagicMock(rpm_used=1, rpm_limit=30, rpd_used=1, rpd_limit=500),
            start_time=0.0,
            request_id="req-1",
            current_user=AuthenticatedUser(user_id="u1", claims={}),
            db=mock_db,
        ):
        if event.startswith("event: chunk"):
            assert generation_complete, "stream emitted model output before full-response sanitization"
        events.append(event)

    rendered = "".join(events)
    assert "concept:benchmark" not in rendered
    assert "Lobban" not in rendered


@pytest.mark.asyncio
async def test_lexi_stream_returns_503_when_quota_check_times_out(
    mock_db,
    mock_store,
    monkeypatch,
):
    async def _stalled_quota(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setenv("LEXI_STREAM_QUOTA_TIMEOUT_SECONDS", "0.01")
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _stalled_quota)

    request_context = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/lexi/stream",
            "headers": [],
        }
    )

    with pytest.raises(HTTPException) as exc:
        await lexi_route.lexi_stream_chat(
            request_context=request_context,
            request=lexi_route.LexiChatRequest(
                user_id="u1",
                session_id=None,  # quota now runs after the ownership check; a new session skips it
                message="hello",
                enable_tts=False,
            ),
            db=mock_db,
            current_user=AuthenticatedUser(user_id="u1", claims={}),
        )

    assert exc.value.status_code == 503
    mock_store.has_session.assert_not_awaited()


def test_sanitize_lexi_response_fixes_escaped_misaligned_bold_markers():
    raw = (
        "1. Daily practice\\*\\* (15 mins), \\*\\*\n"
        "2. Focus on one skill at a time\\*\\*\n"
        "3. Keep \\*\\*good\\*\\* habits"
    )

    sanitized = svc._sanitize_lexi_response(raw)

    assert "Daily practice**" not in sanitized
    assert "(15 mins), **" not in sanitized
    assert "**good**" in sanitized
    assert sanitized.count("**") == 2


async def _run_stream_with_failing_graph(failure, mock_db, monkeypatch, *, tokens=("Hi", " Lan")):
    import api.core.audit_emitter as audit_mod
    import api.services.learner_observation_spool as spool_mod
    import api.services.orchestrator as orch_mod
    from api.services.trace_cag import cache_store
    import api.services.trace_cag.nodes_v2 as nodes_mod

    pipeline = MagicMock()
    pipeline.analyze_for_streaming = AsyncMock(side_effect=failure)
    monkeypatch.setattr(orch_mod, "get_orchestrator", AsyncMock(return_value=MagicMock(pipeline=pipeline)))
    calls = []

    async def _tokens(**kwargs):
        calls.append(kwargs)
        for token in tokens:
            yield token

    monkeypatch.setattr(nodes_mod, "stream_llm_tokens", _tokens)
    # The real persist_trace_observations runs; only the spool behind it is watched.
    write_cache, persist = AsyncMock(), AsyncMock()
    monkeypatch.setattr(cache_store, "_write_cache_entry", write_cache)
    monkeypatch.setattr(spool_mod, "get_learner_observation_spool", lambda: MagicMock(persist_many=persist))
    from api.core.config import settings

    monkeypatch.setattr(settings, "LEARNER_STATE_MODE", "read")
    monkeypatch.setattr(audit_mod, "emit_ai_audit_event", AsyncMock())
    events = [
        event
        async for event in svc.stream_lexi_chat(
            request=lexi_route.LexiChatRequest(user_id="u1", session_id="s1", message="what next?", enable_tts=False),
            session_id="s1",
            prechecked_history=[{"role": "user", "content": "earlier turn"}],
            quota=MagicMock(rpm_used=1, rpm_limit=30, rpd_used=1, rpd_limit=500),
            start_time=0.0,
            request_id="req-1",
            current_user=AuthenticatedUser(user_id="u1", claims={}),
            db=mock_db,
        )
    ]
    done = [e for e in events if e.startswith("event: done")]
    payload = json.loads(done[0].split("data: ", 1)[1]) if done else None
    return events, payload, calls, write_cache, persist


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("graph"), asyncio.TimeoutError()])
async def test_lexi_stream_replies_without_the_graph_when_it_fails(mock_db, mock_store, monkeypatch, failure):
    events, done, calls, write_cache, persist = await _run_stream_with_failing_graph(failure, mock_db, monkeypatch)

    assert not any(e.startswith("event: error") for e in events)
    assert done["lexi_response"] == "Hi Lan"
    assert [m["content"] for m in calls[0]["messages"][1:]] == ["earlier turn", "what next?"]
    # Nothing graded the turn, so nothing may look graded.
    assert done["scores"] is None and done["corrections"] == []
    assert done["metadata"]["degraded"] == type(failure).__name__
    persist.assert_not_awaited()
    write_cache.assert_not_awaited()


@pytest.mark.asyncio
async def test_lexi_stream_context_deadline_also_replies_without_the_graph(mock_db, mock_store, monkeypatch):
    async def _hang(*_args, **_kwargs):
        await asyncio.sleep(60)

    monkeypatch.setattr(svc, "HEARTBEAT_INTERVAL_S", 0.01)
    monkeypatch.setattr(svc, "CONTEXT_DEADLINE_S", 0.05)
    events, done, _, _, persist = await _run_stream_with_failing_graph(_hang, mock_db, monkeypatch)

    assert not any(e.startswith("event: error") for e in events)
    assert done["metadata"]["degraded"] == "TimeoutError"
    persist.assert_not_awaited()


@pytest.mark.asyncio
async def test_lexi_stream_safe_reply_when_the_graph_and_the_provider_both_fail(mock_db, mock_store, monkeypatch):
    _, done, _, _, persist = await _run_stream_with_failing_graph(
        RuntimeError("graph"), mock_db, monkeypatch, tokens=()
    )
    assert done["lexi_response"] == svc.SAFE_FIXED_RESPONSE
    persist.assert_not_awaited()
