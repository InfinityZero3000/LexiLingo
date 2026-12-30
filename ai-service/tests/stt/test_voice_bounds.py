"""Slow speech, broken audio and long texts cost one request, not the session or the server."""

import asyncio
import struct
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, create_autospec

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.auth import AuthenticatedUser, get_current_user
from api.routes import stt as stt_route
from api.routes import tts as tts_route
from api.services import short_clip_stt
from api.services.stt.audio_ingest import HEADER, parse_audio_frame
from api.services.stt.bounded_decode import UnreadableAudioError, decode_bounded
from api.services.stt.config import STTConfig
from api.services.stt.metrics import STTMetrics
from api.services.stt.model_registry import STTModelRegistry
from api.services.stt.schemas import AudioSegment, StartMessage
from api.services.stt.voice_session import VoiceSession
from tests.stt.fakes import FakePrimary, FakePrimarySession, FakeVerifier


@pytest.mark.asyncio
async def test_a_slow_utterance_does_not_end_the_session(tmp_path):
    class SlowOnce(FakePrimarySession):
        calls = 0

        async def finalize(self, audio):
            self.calls += 1
            if self.calls == 1:
                raise asyncio.TimeoutError
            return await super().finalize(audio)

    config = STTConfig(
        temp_dir=str(tmp_path), min_speech_ms=20, min_silence_ms=20, pre_roll_ms=20, verify_enabled=False)
    registry = STTModelRegistry(config, primary=FakePrimary(SlowOnce()), verifier=FakeVerifier())
    registry.status = "ready"
    session = VoiceSession(StartMessage(session_id="s1"), config, registry, STTMetrics())
    await session.start_worker()
    loud, quiet = struct.pack("<h", 5000) * 320, b"\x00\x00" * 320
    for seq, pcm in enumerate([loud, quiet, quiet, loud, quiet, quiet]):
        session.enqueue(parse_audio_frame(HEADER.pack(1, 0, seq, seq * 20) + pcm))
    await asyncio.sleep(0.05)
    assert not session.failed
    await session.stop()
    events = [session.event_queue.get_nowait() for _ in range(session.event_queue.qsize())]
    kinds = [event["type"] for event in events if event["type"] != "stt.partial"]
    assert kinds == ["voice.error", "stt.final", "session_closed"]
    error = next(event for event in events if event["type"] == "voice.error")
    assert (error["code"], error["retryable"]) == ("SERVER_BUSY", True)


@pytest.mark.asyncio
async def test_a_timed_out_transcription_keeps_its_slot_until_its_thread_ends(tmp_path):
    release, running = threading.Event(), []

    class Threaded(FakeVerifier):
        async def verify(self, audio, language):
            await asyncio.to_thread(lambda: (running.append(1), release.wait(5)))
            return await super().verify(audio, language)

    config = STTConfig(temp_dir=str(tmp_path), verify_timeout_ms=30, max_verify_concurrency=1)
    registry = STTModelRegistry(config, primary=FakePrimary(), verifier=Threaded())
    audio = AudioSegment(pcm16=b"\x00\x00", start_ms=0, end_ms=100)
    try:
        for _ in range(4):
            with pytest.raises(asyncio.TimeoutError):
                await registry.verify(audio, "en")
        assert len(running) == 1
    finally:
        release.set()
    await asyncio.sleep(0.05)
    assert (await registry.verify(audio, "en")).text == "verified text"


@pytest.mark.asyncio
async def test_a_short_clip_waits_only_so_long_for_its_turn(monkeypatch):
    monkeypatch.setattr(short_clip_stt, "_SLOT_WAIT_SECONDS", 0.02)
    monkeypatch.setattr(short_clip_stt, "_ONE_AT_A_TIME", asyncio.Lock())
    gateway = SimpleNamespace(invoke=AsyncMock(return_value={"success": True, "data": "heard", "latency_ms": 5}))

    async def clip():
        chunks = iter([b"RIFF0000WAVE", b""])
        audio = SimpleNamespace(filename="a.wav", read=AsyncMock(side_effect=lambda _n: next(chunks)))
        return await short_clip_stt.transcribe_short_clip(
            audio, decode_audio=lambda _path: (short_clip_stt.np.ones(10), 16000),
            gateway_loader=AsyncMock(return_value=gateway))

    async with short_clip_stt._ONE_AT_A_TIME:
        with pytest.raises(short_clip_stt.AudioClipError) as exc:
            await asyncio.wait_for(clip(), 1)
    assert (exc.value.http_status, exc.value.reason) == (503, "timeout")
    gateway.invoke.assert_not_awaited()
    assert await clip() == ("heard", 5)


def test_corrupt_audio_is_unreadable(tmp_path):
    path = tmp_path / "broken.wav"
    path.write_bytes(b"RIFF\x24\x00\x00\x00WAVE" + b"\x01" * 200)
    with pytest.raises(UnreadableAudioError):
        decode_bounded(str(path), 30)


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(stt_route.router, prefix="/stt")
    app.include_router(tts_route.router, prefix="/tts")
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="u", token_type="access", claims={})
    quota = SimpleNamespace(**dict.fromkeys(
        ("rpm_used", "rpm_limit", "rpd_used", "rpd_limit", "tpm_used", "tpm_limit", "tpd_used", "tpd_limit"), 1))
    for route in (stt_route, tts_route):
        monkeypatch.setattr(route, "enforce_user_quota", create_autospec(route.enforce_user_quota, return_value=quota))
        monkeypatch.setattr(route, "emit_ai_audit_event", AsyncMock())
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_corrupt_audio_is_the_clients_error(client, monkeypatch):
    async def transcribe(path, _language, owner=None):
        return decode_bounded(path, 30)

    monkeypatch.setattr(stt_route, "get_stt_service", lambda: SimpleNamespace(transcribe_file=transcribe))
    monkeypatch.setattr(stt_route, "get_stt_config", STTConfig)
    broken = b"RIFF\x24\x00\x00\x00WAVE" + b"\x01" * 200
    assert client.post("/stt/transcribe", files={"audio": ("a.wav", broken, "audio/wav")}).status_code == 422


def test_speech_text_is_bounded(client, monkeypatch):
    speak = AsyncMock(return_value=b"RIFF")
    monkeypatch.setattr(tts_route, "get_tts_service", lambda: None)
    monkeypatch.setattr(tts_route.speech_queue, "synthesize", speak)
    limit = tts_route.MAX_TTS_CHARS
    assert client.post("/tts/synthesize", json={"text": "a" * limit}).status_code == 200
    assert client.post("/tts/synthesize", json={"text": "a" * (limit + 1)}).status_code == 422
    speak.assert_awaited_once()


def test_the_google_fallback_has_a_deadline(client, monkeypatch):
    from unittest.mock import MagicMock

    gtts = MagicMock()
    monkeypatch.setitem(__import__("sys").modules, "gtts", SimpleNamespace(gTTS=gtts))
    monkeypatch.setattr(tts_route, "get_tts_service", MagicMock(side_effect=RuntimeError("no voice")))
    assert client.post("/tts/synthesize", json={"text": "hello"}).status_code == 200
    assert gtts.call_args.kwargs["timeout"] == 5.0


def test_a_recording_is_found_only_inside_the_media_folder(tmp_path):
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    (media / "hello.mp3").write_bytes(b"in")
    (media / "sub" / "x.mp3").write_bytes(b"nested")
    (tmp_path / "other.mp3").write_bytes(b"out")
    assert tts_route.find_local_audio("hello", str(media)) == (b"in", "audio/mpeg")
    for name in ("../other", "sub/x", str(tmp_path / "other")):
        assert tts_route.find_local_audio(name, str(media)) is None
