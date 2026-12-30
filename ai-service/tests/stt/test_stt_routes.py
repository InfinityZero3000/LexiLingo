import struct
import sys
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import jwt

# api.routes eagerly imports analytics routes that require optional KuzuDB.
# Stub only when it is missing: a session-wide MagicMock leaks into the KG tests,
# where `result.has_next()` is always truthy and expansion loops until OOM.
try:
    import kuzu  # noqa: F401
except ImportError:
    sys.modules["kuzu"] = MagicMock()
from api.core import quota_guard
from api.routes import stt as stt_route
from api.services import lexi_turn_store
from api.services.stt.audio_ingest import HEADER
from api.services.stt.config import STTConfig
from api.services.stt.errors import STTErrorCode, STTProtocolError
from api.services.stt.model_registry import STTModelRegistry
from api.services.stt.schemas import FinalTranscriptEvent, StartMessage
from api.services.stt.session_manager import SessionManager
from api.services.stt.voice_session import VoiceSession
from tests.stt.fakes import FakePrimary, FakeVerifier


def _access_token(secret="test-secret"):
    return jwt.encode(
        {
            "sub": "u1",
            "type": "access",
            "iss": "lexilingo-backend",
            "aud": "lexilingo-services",
        },
        secret,
        algorithm="HS256",
    )


def test_websocket_requires_auth(monkeypatch):
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/stt/stream") as socket:
            event = socket.receive_json()
            assert event["type"] == "stt.error"


@pytest.mark.parametrize(
    ("query", "expected_language"),
    [("", "auto"), ("?language=vi-VN", "vi")],
)
def test_legacy_transcribe_normalizes_language_before_inference(
    monkeypatch, tmp_path, query, expected_language
):
    config = STTConfig(temp_dir=str(tmp_path))
    service = MagicMock()
    service.transcribe_file = AsyncMock(return_value={"text": "xin chào"})
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_service", lambda: service)
    monkeypatch.setattr(stt_route, "enforce_user_quota", AsyncMock(return_value=None))
    monkeypatch.setattr(stt_route, "emit_ai_audit_event", AsyncMock())

    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")
    app.dependency_overrides[stt_route.get_current_user] = lambda: (
        stt_route.AuthenticatedUser(
            user_id="u1", token_type="access", claims={}
        )
    )

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/stt/transcribe{query}",
            files={"audio": ("voice.wav", b"RIFF" + b"\x00" * 32, "audio/wav")},
        )

    assert response.status_code == 200
    service.transcribe_file.assert_awaited_once()
    assert service.transcribe_file.await_args.args[1] == expected_language


def test_legacy_transcribe_rejects_unsupported_language_before_inference(
    monkeypatch,
):
    service = MagicMock()
    service.transcribe_file = AsyncMock()
    monkeypatch.setattr(stt_route, "get_stt_service", lambda: service)

    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")
    app.dependency_overrides[stt_route.get_current_user] = lambda: (
        stt_route.AuthenticatedUser(
            user_id="u1", token_type="access", claims={}
        )
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/stt/transcribe?language=ar",
            files={"audio": ("voice.wav", b"RIFF" + b"\x00" * 32, "audio/wav")},
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "language is not supported"
    service.transcribe_file.assert_not_awaited()


def test_websocket_rejects_untrusted_origin(monkeypatch):
    monkeypatch.setattr(stt_route.settings, "ALLOWED_ORIGINS", ["https://app.example"])
    monkeypatch.setattr(stt_route.settings, "CORS_ALLOW_ORIGIN_REGEX", "")
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream", headers={"Origin": "https://evil.example"}
        ) as socket, pytest.raises(WebSocketDisconnect) as exc:
            socket.receive_json()
    assert exc.value.code == 4403


def test_websocket_consumes_subprotocol_ticket_without_bearer(monkeypatch, tmp_path):
    config = STTConfig(temp_dir=str(tmp_path), verify_enabled=False)
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    monkeypatch.setattr(stt_route, "enforce_user_quota", AsyncMock(return_value=None))
    import api.services.stt.voice_ticket as ticket_module

    consume = AsyncMock(return_value="u1")
    monkeypatch.setattr(ticket_module, "consume_voice_ticket", consume)
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/voice")

    ticket = "a" * 43
    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/voice/stream", subprotocols=[f"voice.ticket.{ticket}"]
        ) as socket:
            socket.send_json({"type": "start", "session_id": "s1", "user_id": "u1"})
            assert socket.receive_json()["type"] == "session_started"
            socket.send_json({"type": "stop", "session_id": "s1"})
            while socket.receive_json()["type"] != "session_closed":
                pass

    consume.assert_awaited_once_with(ticket)


def test_invalid_ticket_subprotocol_closes_before_redis(monkeypatch):
    import api.services.stt.voice_ticket as ticket_module

    consume = AsyncMock()
    monkeypatch.setattr(ticket_module, "consume_voice_ticket", consume)
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/voice")

    with TestClient(app) as client, pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            "/api/v1/voice/stream", subprotocols=["voice.ticket.too-short"]
        ):
            pass
    assert exc.value.code == 4401
    consume.assert_not_awaited()


def test_voice_socket_rejects_bearer_without_single_use_ticket(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/voice")

    with TestClient(app) as client, pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            "/api/v1/voice/stream",
            headers={"Authorization": f"Bearer {_access_token()}"},
        ):
            pass
    assert exc.value.code == 4401


@pytest.mark.asyncio
async def test_duplex_session_rejects_missing_owner(monkeypatch):
    from api.core.database import mongodb_manager
    from api.services import lexi_turn_store

    monkeypatch.setattr(mongodb_manager, "_db", MagicMock())
    monkeypatch.setattr(
        lexi_turn_store,
        "ensure_session_owner",
        AsyncMock(return_value={"session_id": "s1"}),
    )

    with pytest.raises(STTProtocolError) as exc:
        await stt_route._ensure_duplex_session_owner("s1", "u1")
    assert exc.value.code == STTErrorCode.SESSION_NOT_FOUND


def test_websocket_rejects_duplex_start_when_feature_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setattr(stt_route.settings, "VOICE_DUPLEX_ENABLED", False)
    config = STTConfig(temp_dir=str(tmp_path))
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {_access_token()}"},
        ) as socket:
            socket.send_json({"type": "start", "session_id": "s1", "duplex": True})
            event = socket.receive_json()
            assert event["type"] == "stt.error"
            assert event["message"] == "Duplex voice is disabled"


def test_websocket_start_ack_and_stop(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    config = STTConfig(
        temp_dir=str(tmp_path),
        min_speech_ms=20,
        min_silence_ms=20,
        verify_enabled=False,
    )
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    quota_calls = []

    async def allow_quota(*args, **kwargs):
        quota_calls.append((args, kwargs))
        return None

    monkeypatch.setattr(stt_route, "enforce_user_quota", allow_quota)
    monkeypatch.setattr(
        stt_route, "enforce_llm_quota", create_autospec(quota_guard.enforce_llm_quota)
    )
    token = _access_token()
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {token}"},
        ) as socket:
            socket.send_json(
                {
                    "type": "start",
                    "session_id": "s1",
                    "user_id": "u1",
                    "sample_rate": 16000,
                    "channels": 1,
                    "format": "pcm16",
                }
            )
            assert socket.receive_json()["type"] == "session_started"
            assert quota_calls[0][0][:2] == ("u1", "stt.stream")
            pcm = struct.pack("<h", 5000) * 320
            socket.send_bytes(HEADER.pack(1, 0, 0, 0) + pcm)
            messages = [socket.receive_json(), socket.receive_json()]
            assert {message["type"] for message in messages} == {"ack", "stt.partial"}
            socket.send_json({"type": "stop", "session_id": "s1"})
            while socket.receive_json()["type"] != "session_closed":
                pass


def test_a_frame_sent_after_the_server_ended_the_session_is_ignored(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    config = STTConfig(temp_dir=str(tmp_path), verify_enabled=False)
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    monkeypatch.setattr(stt_route, "enforce_user_quota", AsyncMock(return_value=None))
    released = []
    release = manager.release_connection
    monkeypatch.setattr(
        manager, "release_connection", lambda user_id: (released.append(user_id), release(user_id))
    )
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream", headers={"Authorization": f"Bearer {_access_token()}"}
        ) as socket:
            socket.send_json(
                {
                    "type": "start", "session_id": "s1", "user_id": "u1",
                    "sample_rate": 16000, "channels": 1, "format": "pcm16",
                }
            )
            assert socket.receive_json()["type"] == "session_started"
            client.portal.call(manager.close, "s1", "engine_error")
            closed = socket.receive_json()
            assert (closed["type"], closed["reason"]) == ("session_closed", "engine_error")
            # Leaving the block raises whatever the route raised.
            socket.send_bytes(HEADER.pack(1, 0, 0, 0) + struct.pack("<h", 5000) * 320)
    assert released == ["u1"]


def test_websocket_final_event_starts_duplex_turn(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setattr(stt_route.settings, "VOICE_DUPLEX_ENABLED", True)
    config = STTConfig(temp_dir=str(tmp_path), verify_enabled=False)
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    monkeypatch.setattr(stt_route, "_ensure_duplex_session_owner", AsyncMock())

    async def allow_quota(*_args, **_kwargs):
        return None

    monkeypatch.setattr(stt_route, "enforce_user_quota", allow_quota)
    monkeypatch.setattr(
        stt_route, "enforce_llm_quota", create_autospec(quota_guard.enforce_llm_quota)
    )
    import api.services.stt.duplex_turn as duplex_module

    class FakeTurn:
        def __init__(
            self, send_json, _send_bytes, persist=None, system_extra="", tts_speed=1.0,
            learner_level="", history=None,
        ):
            assert learner_level == "A2"
            assert history == [{"role": "user", "content": "Earlier."}]
            self.send_json = send_json
            assert persist is not None
            assert system_extra == ""
            assert tts_speed == 0.75

        async def run(self, final, *, turn_seq, tts_enabled):
            assert turn_seq == 1
            assert tts_enabled is False
            await self.send_json(
                {
                    "type": "turn_started",
                    "session_id": final["session_id"],
                    "turn_id": final["turn_id"],
                }
            )
            return False

    refund = create_autospec(quota_guard.refund_daily_request)
    monkeypatch.setattr(stt_route, "refund_daily_request", refund)
    monkeypatch.setattr("api.core.database.mongodb_manager", MagicMock())
    monkeypatch.setattr("api.services.lexi_memory.load_memory_block", AsyncMock(return_value=""))
    monkeypatch.setattr(
        "api.services.lexi_turn_store.prepare_existing_lexi_session",
        create_autospec(
            lexi_turn_store.prepare_existing_lexi_session,
            return_value=[{"role": "user", "content": "Earlier."}],
        ),
    )
    monkeypatch.setattr(duplex_module, "DuplexTurn", FakeTurn)
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {_access_token()}"},
        ) as socket:
            socket.send_json(
                {
                    "type": "start",
                    "session_id": "s1",
                    "user_id": "u1",
                    "duplex": True,
                    "tts_enabled": False,
                    "tts_speed": 0.75,
                    "learner_level": "A2",
                }
            )
            assert socket.receive_json()["type"] == "session_started"
            manager.sessions["s1"].event_queue.put_nowait(
                {"type": "stt.final", "session_id": "s1", "turn_id": "t1", "text": "Hi"}
            )
            assert socket.receive_json()["type"] == "stt.final"
            assert socket.receive_json()["type"] == "turn_started"
            socket.send_json({"type": "stop", "session_id": "s1"})
            while socket.receive_json()["type"] != "session_closed":
                pass


    refund.assert_awaited_once()
    assert refund.await_args.args[:2] == ("u1", quota_guard.LLM_FREE_TIER_KEY)


def test_voice_turn_quota_rejection_does_not_start_turn(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setattr(stt_route.settings, "VOICE_DUPLEX_ENABLED", True)
    config = STTConfig(temp_dir=str(tmp_path), verify_enabled=False)
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    monkeypatch.setattr(stt_route, "_ensure_duplex_session_owner", AsyncMock())
    monkeypatch.setattr(stt_route, "enforce_user_quota", AsyncMock(return_value=None))
    quota = create_autospec(
        quota_guard.enforce_llm_quota,
        side_effect=HTTPException(
            status_code=429,
            detail={"reason": "free_daily_limit", "retry_after": 3600},
        ),
    )
    monkeypatch.setattr(stt_route, "enforce_llm_quota", quota)
    import api.services.stt.duplex_turn as duplex_module

    turn = MagicMock()
    monkeypatch.setattr(duplex_module, "DuplexTurn", turn)
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {_access_token()}"},
        ) as socket:
            socket.send_json({"type": "start", "session_id": "s1", "duplex": True})
            assert socket.receive_json()["type"] == "session_started"
            manager.sessions["s1"].event_queue.put_nowait(
                {"type": "stt.final", "session_id": "s1", "turn_id": "t1", "text": "Hi"}
            )
            assert socket.receive_json()["type"] == "stt.final"
            error = socket.receive_json()
            assert (error["type"], error["code"]) == ("voice.error", "QUOTA_EXCEEDED")
            assert (error["reason"], error["retry_after"]) == ("free_daily_limit", 3600)
            socket.send_json({"type": "stop", "session_id": "s1"})
            while socket.receive_json()["type"] != "session_closed":
                pass

    turn.assert_not_called()
    quota.assert_awaited_once_with("u1", "voice.turn", text="Hi")


def test_websocket_rejects_token_without_access_type(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    token = jwt.encode(
        {
            "sub": "u1",
            "iss": "lexilingo-backend",
            "aud": "lexilingo-services",
        },
        "test-secret",
        algorithm="HS256",
    )
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {token}"},
        ) as socket:
            assert socket.receive_json()["code"] == "INVALID_START"


def test_websocket_start_message_times_out(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    config = STTConfig(
        temp_dir=str(tmp_path),
        first_message_timeout_seconds=0.01,
    )
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    token = _access_token()
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {token}"},
        ) as socket:
            event = socket.receive_json()
            assert event["message"] == "Start message timeout"


def test_dropped_socket_marks_session_disconnected_for_resume(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    config = STTConfig(temp_dir=str(tmp_path))
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)

    async def allow_quota(*args, **kwargs):
        return None

    monkeypatch.setattr(stt_route, "enforce_user_quota", allow_quota)
    monkeypatch.setattr(
        stt_route, "enforce_llm_quota", create_autospec(quota_guard.enforce_llm_quota)
    )
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {_access_token()}"},
        ) as socket:
            socket.send_json({"type": "start", "session_id": "s1", "user_id": "u1"})
            assert socket.receive_json()["type"] == "session_started"

    session = manager.sessions["s1"]
    assert not session.closed and session.disconnected_at is not None


def test_websocket_resume_replays_final_transcripts(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    config = STTConfig(temp_dir=str(tmp_path))
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=FakeVerifier())
    registry.status = "ready"
    manager = SessionManager(config, registry)
    session = VoiceSession(
        StartMessage(session_id="s1", user_id="u1"),
        config,
        registry,
        manager.metrics,
    )
    final = FinalTranscriptEvent(
        session_id="s1",
        utterance_id="u1",
        turn_id="t1",
        text="hello.",
        start_ms=0,
        end_ms=1000,
        confidence=0.9,
        confidence_source="test",
        source="moonshine",
        verified=False,
        uncertain=False,
        needs_confirmation=False,
    )
    session.transcripts.add_final(final)
    session.event_queue.put_nowait(final.model_dump())
    manager.sessions["s1"] = session
    monkeypatch.setattr(stt_route, "get_stt_config", lambda: config)
    monkeypatch.setattr(stt_route, "get_stt_sessions", lambda: manager)
    token = _access_token()
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/api/v1/stt")

    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/stt/stream",
            headers={"Authorization": f"Bearer {token}"},
        ) as socket:
            socket.send_json({"type": "resume", "session_id": "s1", "last_seq": -1})
            assert socket.receive_json()["resumed"] is True
            replay = socket.receive_json()
            assert replay["type"] == "stt.final"
            assert replay["replayed"] is True
            socket.send_json({"type": "stop", "session_id": "s1"})
            assert socket.receive_json()["type"] == "session_closed"
