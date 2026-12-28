"""Tests for lexi_chat routes not covered by test_lexi_session_management.py.

Covers: create_session, lexi_chat (POST /chat), messages/paged,
messages/metadata, lexi_health, and pipeline helper extraction.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

from api.routes import lexi_chat as lexi_route
from api.services import lexi_chat_service as svc
from api.services import lexi_chat_schemas
from api.services import lexi_turn_hints
from api.services import lexi_turn_store
from api.core.auth import AuthenticatedUser


def _llm_quota_mock(**kwargs):
    """enforce_llm_quota mocked with its real signature (autospec)."""
    from unittest.mock import create_autospec

    from api.core import quota_guard

    return create_autospec(quota_guard.enforce_llm_quota, **kwargs)


# ─── Shared fixtures ──────────────────────────────────────────────────────────

def _user(user_id: str = "u1") -> AuthenticatedUser:
    u = MagicMock(spec=AuthenticatedUser)
    u.user_id = user_id
    u.roles = []
    return u


def _quota():
    q = MagicMock()
    q.rpm_used = 1
    q.rpm_limit = 60
    q.rpd_used = 1
    q.rpd_limit = 1000
    q.tpm_used = 100
    q.tpm_limit = 100_000
    q.tpd_used = 100
    q.tpd_limit = 1_000_000
    return q


@pytest.fixture()
def mock_store(monkeypatch):
    store = MagicMock()
    store.has_session = AsyncMock(return_value=False)
    store.get_messages = AsyncMock(return_value=[])
    store.set_session = AsyncMock()
    store.init_messages = AsyncMock()
    store.append_message = AsyncMock()
    store.get_session = AsyncMock(return_value=None)
    store.delete_session = AsyncMock()
    store.delete_messages = AsyncMock()
    monkeypatch.setattr(lexi_turn_store, "lexi_store", store)
    return store


@pytest.fixture()
def mock_idempotency(monkeypatch):
    idem = MagicMock()
    idem.replay_or_claim = AsyncMock(return_value=None)
    idem.finish = AsyncMock()
    monkeypatch.setattr(lexi_turn_store, "lexi_idempotency_store", idem)
    return idem


def _make_db(session_doc=None, msg_docs=None, count=0):
    db = MagicMock()

    lexi_sessions = MagicMock()
    lexi_sessions.find_one = AsyncMock(return_value=session_doc)
    lexi_sessions.update_one = AsyncMock()
    lexi_sessions.delete_one = AsyncMock()

    lexi_messages = MagicMock()
    lexi_messages.insert_many = AsyncMock()
    lexi_messages.delete_many = AsyncMock()
    lexi_messages.count_documents = AsyncMock(return_value=count)

    docs = msg_docs or []
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=docs)
    lexi_messages.find.return_value = cursor

    def _get(name):
        if name == "lexi_sessions":
            return lexi_sessions
        if name == "lexi_messages":
            return lexi_messages
        return MagicMock()

    db.__getitem__.side_effect = _get
    return db


# ─── create_lexi_session ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_lexi_session_returns_session_id(mock_store, monkeypatch):
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    db = _make_db()
    user = _user()

    result = await lexi_route.create_lexi_session(
        request=lexi_route.LexiSessionRequest(user_id="u1"),
        db=db,
        current_user=user,
    )

    assert result.success is True
    assert len(result.session_id) == 36  # UUID
    assert result.persona == "lexi"
    mock_store.set_session.assert_awaited_once()
    mock_store.init_messages.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_lexi_session_writes_to_mongo(mock_store, monkeypatch):
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    db = _make_db()

    await lexi_route.create_lexi_session(
        request=lexi_route.LexiSessionRequest(user_id="u1"),
        db=db,
        current_user=_user(),
    )

    db["lexi_sessions"].update_one.assert_awaited_once()
    call_kwargs = db["lexi_sessions"].update_one.call_args
    assert call_kwargs[1]["upsert"] is True


# ─── lexi_chat (POST /chat) ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lexi_chat_returns_response(mock_store, mock_idempotency, monkeypatch):
    """Happy path: pipeline succeeds, response contains lexi_response."""
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    monkeypatch.setattr(lexi_route, "emit_ai_audit_event", AsyncMock())

    pipeline_result = svc.PipelineResult(
        lexi_response="Squawk! Great question!",
        user_text="Hello Lexi",
        message_id="msg-1",
        session_id="sess-1",
        model_used="trace-cag",
        metadata={"pipeline_steps": [], "latency_ms": 100, "quota": {}},
    )
    monkeypatch.setattr(svc, "run_lexi_pipeline", AsyncMock(return_value=pipeline_result))

    db = _make_db()
    request_ctx = MagicMock()
    request_ctx.headers = {"X-Request-Id": "req-1"}

    result = await lexi_route.lexi_chat(
        request_context=request_ctx,
        request=lexi_route.LexiChatRequest(user_id="u1", message="Hello Lexi"),
        x_idempotency_key=None,
        db=db,
        current_user=_user(),
    )

    assert result.success is True
    assert result.lexi_response == "Squawk! Great question!"
    assert result.session_id == "sess-1"


@pytest.mark.asyncio
async def test_lexi_chat_returns_cached_idempotency_response(mock_store, mock_idempotency, monkeypatch):
    """When idempotency key matches, cached response is returned without running pipeline."""
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    enforce_quota = create_autospec(lexi_route.enforce_llm_quota, return_value=_quota())
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", enforce_quota)
    # A replay needs a session id: a request without one gets a fresh uuid, so
    # its key can never match anything stored.
    mock_store.get_session.return_value = {"session_id": "s1", "user_id": "u1"}

    cached = lexi_route.LexiChatResponse(
        session_id="s1", message_id="m1", lexi_response="Cached!"
    ).model_dump()
    mock_idempotency.replay_or_claim.return_value = cached

    run_pipeline = AsyncMock()
    monkeypatch.setattr(svc, "run_lexi_pipeline", run_pipeline)

    db = _make_db()
    request_ctx = MagicMock()
    request_ctx.headers = {}

    result = await lexi_route.lexi_chat(
        request_context=request_ctx,
        request=lexi_route.LexiChatRequest(user_id="u1", session_id="s1", message="Hello"),
        x_idempotency_key="key-123",
        db=db,
        current_user=_user(),
    )

    assert result.lexi_response == "Cached!"
    run_pipeline.assert_not_called()
    enforce_quota.assert_not_awaited()


# ─── native_language ──────────────────────────────────────────────────────────

def test_idempotency_request_hash_differs_by_native_language():
    """Two otherwise-identical requests in different native languages must not
    collide on the same idempotency key — a Japanese learner's reply shouldn't
    surface a cached Vietnamese-hint response (or vice versa)."""
    base = dict(user_id="u1", session_id="s1", message="Hello Lexi")
    req_vi = lexi_chat_schemas.LexiChatRequest(**base, native_language="vi")
    req_ja = lexi_chat_schemas.LexiChatRequest(**base, native_language="ja")

    assert lexi_turn_store.idempotency_request_hash(req_vi) != lexi_turn_store.idempotency_request_hash(req_ja)


def test_lexi_chat_request_defaults_native_language_to_vi():
    request = lexi_route.LexiChatRequest(user_id="u1", message="Hello")
    assert request.native_language == "vi"


@pytest.mark.asyncio
async def test_lexi_chat_passes_native_language_into_learner_profile(
    mock_store, mock_idempotency, monkeypatch
):
    """native_language="ja" must reach orchestrator.process as a mapped
    learner_profile["native_language"] = "Japanese", not the Vietnamese default."""
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    monkeypatch.setattr(lexi_route, "emit_ai_audit_event", AsyncMock())

    orchestrator = MagicMock()
    orchestrator.process = AsyncMock(
        return_value={"tutor_response": "Good job!", "metadata": {}}
    )
    monkeypatch.setattr(
        "api.services.orchestrator.get_orchestrator", AsyncMock(return_value=orchestrator)
    )

    db = _make_db()
    request_ctx = MagicMock()
    request_ctx.headers = {"X-Request-Id": "req-ja"}

    await lexi_route.lexi_chat(
        request_context=request_ctx,
        request=lexi_route.LexiChatRequest(
            user_id="u1", message="Hello Lexi", native_language="ja"
        ),
        x_idempotency_key=None,
        db=db,
        current_user=_user(),
    )

    orchestrator.process.assert_awaited_once()
    learner_profile = orchestrator.process.call_args.kwargs["learner_profile"]
    assert learner_profile["native_language"] == "Japanese"


@pytest.mark.asyncio
async def test_lexi_chat_uses_hot_cached_session_without_mongo_lookup(
    mock_store,
    mock_idempotency,
    monkeypatch,
):
    """Hot cache path should avoid Mongo session ownership lookup before pipeline."""
    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    monkeypatch.setattr(lexi_route, "emit_ai_audit_event", AsyncMock())

    cached_history = [{"role": "user", "content": "previous turn"}]
    mock_store.get_session.return_value = {"session_id": "s1", "user_id": "u1"}
    mock_store.get_messages.return_value = cached_history

    pipeline_result = svc.PipelineResult(
        lexi_response="Fast cached path",
        user_text="Hello again",
        message_id="msg-1",
        session_id="s1",
        model_used="trace-cag",
        metadata={"pipeline_steps": [], "latency_ms": 50, "quota": {}},
    )
    run_pipeline = AsyncMock(return_value=pipeline_result)
    monkeypatch.setattr(svc, "run_lexi_pipeline", run_pipeline)

    db = _make_db(session_doc={"session_id": "s1", "user_id": "u1"})
    request_ctx = MagicMock()
    request_ctx.headers = {}

    result = await lexi_route.lexi_chat(
        request_context=request_ctx,
        request=lexi_route.LexiChatRequest(
            user_id="u1",
            session_id="s1",
            message="Hello again",
        ),
        x_idempotency_key=None,
        db=db,
        current_user=_user("u1"),
    )

    assert result.lexi_response == "Fast cached path"
    db["lexi_sessions"].find_one.assert_not_awaited()
    assert run_pipeline.await_args.kwargs["history"] == cached_history


@pytest.mark.asyncio
async def test_lexi_chat_quota_exceeded_raises_429(mock_store, monkeypatch):
    """Quota enforcement raises HTTPException 429 before pipeline runs."""
    from fastapi import HTTPException

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: uid)
    monkeypatch.setattr(
        lexi_route,
        "enforce_llm_quota",
        _llm_quota_mock(side_effect=HTTPException(status_code=429, detail="quota exceeded")),
    )
    run_pipeline = AsyncMock()
    monkeypatch.setattr(svc, "run_lexi_pipeline", run_pipeline)

    db = _make_db()
    request_ctx = MagicMock()
    request_ctx.headers = {}

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.lexi_chat(
            request_context=request_ctx,
            request=lexi_route.LexiChatRequest(user_id="u1", message="Hello"),
            x_idempotency_key=None,
            db=db,
            current_user=_user(),
        )

    assert exc_info.value.status_code == 429
    run_pipeline.assert_not_called()


@pytest.mark.asyncio
async def test_lexi_chat_rejects_session_owned_by_another_user(
    mock_store,
    mock_idempotency,
    monkeypatch,
):
    """A supplied session_id must belong to the authenticated user before idempotency/pipeline."""
    from fastapi import HTTPException

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))

    mock_store.has_session = AsyncMock(return_value=False)
    mock_store.get_messages = AsyncMock(return_value=[])
    db = _make_db(session_doc={"session_id": "sess-other", "user_id": "owner-1"})

    run_pipeline = AsyncMock()
    monkeypatch.setattr(svc, "run_lexi_pipeline", run_pipeline)

    request_ctx = MagicMock()
    request_ctx.headers = {}

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.lexi_chat(
            request_context=request_ctx,
            request=lexi_route.LexiChatRequest(
                user_id="attacker-1",
                session_id="sess-other",
                message="continue",
            ),
            x_idempotency_key="key-123",
            db=db,
            current_user=_user("attacker-1"),
        )

    assert exc_info.value.status_code == 403
    run_pipeline.assert_not_called()
    mock_idempotency.replay_or_claim.assert_not_called()


@pytest.mark.asyncio
async def test_lexi_chat_rejects_unknown_supplied_session_id(
    mock_store,
    mock_idempotency,
    monkeypatch,
):
    """Unknown client-supplied session_id is not silently created."""
    from fastapi import HTTPException

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))

    mock_store.has_session = AsyncMock(return_value=False)
    mock_store.get_session = AsyncMock(return_value=None)
    mock_store.get_messages = AsyncMock(return_value=[])
    db = _make_db(session_doc=None)

    run_pipeline = AsyncMock()
    monkeypatch.setattr(svc, "run_lexi_pipeline", run_pipeline)

    request_ctx = MagicMock()
    request_ctx.headers = {}

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.lexi_chat(
            request_context=request_ctx,
            request=lexi_route.LexiChatRequest(
                user_id="u1",
                session_id="missing-session",
                message="hello",
            ),
            x_idempotency_key="key-123",
            db=db,
            current_user=_user("u1"),
        )

    assert exc_info.value.status_code == 404
    run_pipeline.assert_not_called()
    mock_idempotency.replay_or_claim.assert_not_called()


@pytest.mark.asyncio
async def test_lexi_stream_rejects_session_owned_by_another_user(
    mock_store,
    monkeypatch,
):
    """Streaming endpoint should fail ownership preflight before returning SSE 200."""
    from fastapi import HTTPException

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))

    db = _make_db(session_doc={"session_id": "sess-other", "user_id": "owner-1"})
    request_ctx = MagicMock()
    request_ctx.headers = {}

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.lexi_stream_chat(
            request_context=request_ctx,
            request=lexi_route.LexiChatRequest(
                user_id="attacker-1",
                session_id="sess-other",
                message="hello",
            ),
            db=db,
            current_user=_user("attacker-1"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_lexi_stream_rejects_unknown_supplied_session_id(
    mock_store,
    monkeypatch,
):
    """Unknown client-supplied session_id should fail before the stream opens."""
    from fastapi import HTTPException

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    mock_store.get_session = AsyncMock(return_value=None)

    db = _make_db(session_doc=None)
    request_ctx = MagicMock()
    request_ctx.headers = {}

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.lexi_stream_chat(
            request_context=request_ctx,
            request=lexi_route.LexiChatRequest(
                user_id="u1",
                session_id="missing-session",
                message="hello",
            ),
            db=db,
            current_user=_user("u1"),
        )

    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_lexi_stream_hands_the_service_the_wait_before_the_handler(mock_store, monkeypatch):
    """`pre_handler_ms` is what the request spent before the handler's own clock started."""
    import time

    from fastapi import Request

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    stream = create_autospec(svc.stream_lexi_chat, return_value=iter(()))
    monkeypatch.setattr(svc, "stream_lexi_chat", stream)

    scope = {
        "type": "http", "method": "POST", "path": "/api/v1/lexi/stream", "headers": [],
        "state": {"received_at": time.time() - 0.4},
    }
    await lexi_route.lexi_stream_chat(
        request_context=Request(scope),
        request=lexi_route.LexiChatRequest(user_id="u1", message="hello"),
        db=_make_db(session_doc=None),
        current_user=_user("u1"),
    )

    assert 390 <= stream.call_args.kwargs["pre_handler_ms"] < 5000


@pytest.mark.asyncio
async def test_lexi_stream_without_a_stamp_reports_no_wait(mock_store, monkeypatch):
    from fastapi import Request

    monkeypatch.setattr(lexi_route, "enforce_user_scope", lambda cu, uid: cu.user_id)
    monkeypatch.setattr(lexi_route, "enforce_llm_quota", _llm_quota_mock(return_value=_quota()))
    stream = create_autospec(svc.stream_lexi_chat, return_value=iter(()))
    monkeypatch.setattr(svc, "stream_lexi_chat", stream)

    await lexi_route.lexi_stream_chat(
        request_context=Request({"type": "http", "method": "POST", "path": "/x", "headers": []}),
        request=lexi_route.LexiChatRequest(user_id="u1", message="hello"),
        db=_make_db(session_doc=None),
        current_user=_user("u1"),
    )

    assert stream.call_args.kwargs["pre_handler_ms"] is None


# ─── get_lexi_messages_paged ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_lexi_messages_paged_returns_empty_page(monkeypatch):
    """No messages → pagination with empty list and zero count."""
    session_doc = {"session_id": "s1", "user_id": "u1"}
    db = _make_db(session_doc=session_doc, msg_docs=[], count=0)
    monkeypatch.setattr(lexi_turn_store, "ensure_session_owner", AsyncMock(return_value=session_doc))

    result = await lexi_route.get_lexi_messages_paged(
        session_id="s1",
        limit=20,
        cursor=None,
        db=db,
        current_user=_user(),
    )

    assert result["success"] is True
    assert result["messages"] == []
    assert result["pagination"]["total_count"] == 0
    assert result["pagination"]["has_more"] is False


@pytest.mark.asyncio
async def test_get_lexi_messages_paged_returns_messages(monkeypatch):
    """2 messages returned, pagination reflects count."""
    from bson import ObjectId as OID
    doc1 = {"id": "m1", "session_id": "s1", "role": "user", "content": "Hi", "timestamp": "2024-01-01T00:00:00", "_id": OID()}
    doc2 = {"id": "m2", "session_id": "s1", "role": "assistant", "content": "Hello!", "timestamp": "2024-01-01T00:00:01", "_id": OID()}
    session_doc = {"session_id": "s1", "user_id": "u1"}
    db = _make_db(session_doc=session_doc, msg_docs=[doc2, doc1], count=2)
    monkeypatch.setattr(lexi_turn_store, "ensure_session_owner", AsyncMock(return_value=session_doc))

    result = await lexi_route.get_lexi_messages_paged(
        session_id="s1",
        limit=20,
        cursor=None,
        db=db,
        current_user=_user(),
    )

    assert result["success"] is True
    assert len(result["messages"]) == 2
    assert result["pagination"]["total_count"] == 2


@pytest.mark.asyncio
async def test_get_lexi_messages_paged_invalid_limit_raises_400(monkeypatch):
    from fastapi import HTTPException

    session_doc = {"session_id": "s1", "user_id": "u1"}
    db = _make_db(session_doc=session_doc)
    monkeypatch.setattr(lexi_turn_store, "ensure_session_owner", AsyncMock(return_value=session_doc))

    with pytest.raises(HTTPException) as exc_info:
        await lexi_route.get_lexi_messages_paged(
            session_id="s1",
            limit=0,
            cursor=None,
            db=db,
            current_user=_user(),
        )

    assert exc_info.value.status_code == 400


# ─── get_lexi_messages_metadata ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_lexi_messages_metadata_empty_session(monkeypatch):
    """No messages → all nulls in metadata."""
    session_doc = {"session_id": "s1", "user_id": "u1"}
    db = _make_db(session_doc=session_doc, count=0)
    monkeypatch.setattr(lexi_turn_store, "ensure_session_owner", AsyncMock(return_value=session_doc))

    result = await lexi_route.get_lexi_messages_metadata(
        session_id="s1",
        db=db,
        current_user=_user(),
    )

    assert result["success"] is True
    assert result["metadata"]["total_count"] == 0
    assert result["metadata"]["has_messages"] is False
    assert result["metadata"]["latest_cursor"] is None


@pytest.mark.asyncio
async def test_get_lexi_messages_metadata_with_messages(monkeypatch):
    """2 messages → cursors and timestamps populated."""
    from bson import ObjectId as OID
    latest = {"timestamp": "2024-01-02T00:00:00", "_id": OID()}
    oldest = {"timestamp": "2024-01-01T00:00:00", "_id": OID()}

    session_doc = {"session_id": "s1", "user_id": "u1"}
    db = _make_db(session_doc=session_doc, count=2)
    monkeypatch.setattr(lexi_turn_store, "ensure_session_owner", AsyncMock(return_value=session_doc))

    # Override find to return latest/oldest in the right order per call
    call_count = [0]
    async def _to_list(length):
        call_count[0] += 1
        return [latest] if call_count[0] == 1 else [oldest]

    cursor_mock = MagicMock()
    cursor_mock.sort.return_value = cursor_mock
    cursor_mock.limit.return_value = cursor_mock
    cursor_mock.to_list = _to_list
    db["lexi_messages"].find.return_value = cursor_mock

    result = await lexi_route.get_lexi_messages_metadata(
        session_id="s1",
        db=db,
        current_user=_user(),
    )

    assert result["metadata"]["total_count"] == 2
    assert result["metadata"]["has_messages"] is True
    assert result["metadata"]["latest_cursor"] is not None
    assert result["metadata"]["oldest_cursor"] is not None


# ─── lexi_health ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lexi_health_returns_ok():
    result = await lexi_route.lexi_health()
    assert result["status"] == "ok"
    assert result["service"] == "lexi-chat"
    assert "text-chat" in result["capabilities"]


# ─── _build_suggested_practice ───────────────────────────────────────────────

def test_suggested_practice_built_from_the_error_concept_not_a_generic_scan():
    """Must use the concept diagnose_node traced THIS mistake to, via
    KnowledgeGraphServiceV3.get_concepts() for the display title — not
    a generic low-mastery scan."""
    fake_kg = MagicMock()
    fake_kg.get_concepts.return_value = {
        "concept:past_simple": {"title": "Past Simple Tense"},
    }
    with patch("api.services.kg_service_v3.get_kg_service", lambda: fake_kg):
        result = lexi_turn_hints._build_suggested_practice(
            ["concept:past_simple", "concept:articles"], has_correction=True
        )

    assert result is not None
    assert result.concept_id == "concept:past_simple"
    assert result.concept_title == "Past Simple Tense"
    assert result.prompt == (
        'Quiz me with one short question on "Past Simple Tense". '
        "Don't give the answer until I reply."
    )
    assert result.prompt.isascii()


def test_suggested_practice_is_none_without_a_correction():
    """A clean sentence shouldn't get nagged with a practice suggestion."""
    result = lexi_turn_hints._build_suggested_practice(["concept:past_simple"], has_correction=False)
    assert result is None


def test_suggested_practice_is_none_without_weak_concepts():
    result = lexi_turn_hints._build_suggested_practice([], has_correction=True)
    assert result is None


# ─── _build_session_recap ────────────────────────────────────────────────────

def _make_recap_db(session_doc=None, message_doc=None):
    db = MagicMock()
    lexi_sessions = MagicMock()
    lexi_sessions.find_one = AsyncMock(return_value=session_doc)
    lexi_messages = MagicMock()
    lexi_messages.find_one = AsyncMock(return_value=message_doc)

    def _get(name):
        return {"lexi_sessions": lexi_sessions, "lexi_messages": lexi_messages}[name]

    db.__getitem__.side_effect = _get
    return db, lexi_sessions, lexi_messages


@pytest.mark.asyncio
async def test_session_recap_uses_last_user_message_from_most_recent_session():
    db, sessions, messages = _make_recap_db(
        session_doc={"session_id": "old-session"},
        message_doc={"content": "I want to talk about my dream job."},
    )

    recap = await lexi_turn_hints._build_session_recap(db, "user-1", "new-session")

    assert recap == "I want to talk about my dream job."
    sessions.find_one.assert_awaited_once()
    call_kwargs = sessions.find_one.call_args
    query = call_kwargs.args[0]
    assert query["user_id"] == "user-1"
    assert query["session_id"] == {"$ne": "new-session"}


@pytest.mark.asyncio
async def test_session_recap_is_none_when_no_prior_session_exists():
    db, _, _ = _make_recap_db(session_doc=None)
    recap = await lexi_turn_hints._build_session_recap(db, "user-1", "new-session")
    assert recap is None


@pytest.mark.asyncio
async def test_session_recap_truncates_long_messages():
    db, _, _ = _make_recap_db(
        session_doc={"session_id": "old-session"},
        message_doc={"content": "x" * 500},
    )
    recap = await lexi_turn_hints._build_session_recap(db, "user-1", "new-session")
    assert recap is not None
    assert len(recap) == 150
