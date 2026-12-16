import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from fastapi import HTTPException, UploadFile

from api.core.auth import AuthenticatedUser
from api.routes.pronunciation import assess_pronunciation, score_pronunciation
from api.services.model_gateway import ModelGateway


def _gateway(text: str, fails: bool = False) -> ModelGateway:
    """The real gateway over a fake model, so a wrong call fails here too."""

    class Model:
        async def transcribe_path(self, path, language):
            if fails:
                raise RuntimeError("boom")
            return SimpleNamespace(text=text, confidence=0.6)

    async def loader():
        return Model()

    gateway = ModelGateway()
    gateway.register(name="pronunciation", model_type="pronunciation", loader_fn=loader)
    return gateway


def _stub_route(monkeypatch, gateway, samples: int = 16000):
    quota = SimpleNamespace(**{f"{unit}_{kind}": 1 for unit in ("rpm", "rpd", "tpm", "tpd") for kind in ("used", "limit")})
    monkeypatch.setattr("api.routes.pronunciation.enforce_user_quota", AsyncMock(return_value=quota))
    monkeypatch.setattr("api.routes.pronunciation.emit_ai_audit_event", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "api.routes.pronunciation._decode_audio_file",
        lambda path: (np.zeros(samples, dtype=np.float32), 16000),
    )
    monkeypatch.setattr("api.routes.pronunciation.get_gateway", AsyncMock(return_value=gateway))


async def _assess(target: str):
    request = MagicMock()
    request.headers = {}
    audio = UploadFile(filename="recording.wav", file=BytesIO(b"RIFF0000fake-wav"))
    user = AuthenticatedUser(user_id="user-1", claims={})
    return await assess_pronunciation(request, audio=audio, target_text=target, current_user=user)


@pytest.mark.parametrize(
    ("heard", "target", "low", "high"),
    [
        ("Vocabulary.", "vocabulary", 80, 100),
        ("3.", "three", 80, 100),
        ("Look forward to.", "look forward to", 80, 100),
        ("tree.", "three", 30, 59),
        ("banana", "vocabulary", 0, 30),
        ("look forward", "look forward to", 60, 79),
        ("", "hello", 0, 0),
    ],
)
def test_score_follows_what_was_heard(heard, target, low, high):
    assert low <= score_pronunciation(heard, target, 0.6) <= high


@pytest.mark.asyncio
async def test_assess_pronunciation_returns_the_transcript_and_score(monkeypatch):
    _stub_route(monkeypatch, _gateway("Hello."))

    result = await _assess("hello")

    assert result["success"] is True
    assert result["overall_score"] == 100.0
    assert result["transcription"] == "Hello."


@pytest.mark.asyncio
async def test_assess_pronunciation_never_prints_a_misheard_swear_word(monkeypatch):
    _stub_route(monkeypatch, _gateway("Shit."))

    result = await _assess("ship")

    assert result["transcription"] == ""
    assert result["overall_score"] < 60


@pytest.mark.asyncio
@pytest.mark.parametrize(("gateway", "samples", "status"), [
    (_gateway("", fails=True), 16000, 503),
    (_gateway("hello"), 16000 * 31, 413),
])
async def test_assess_pronunciation_refuses(monkeypatch, gateway, samples, status):
    _stub_route(monkeypatch, gateway, samples)

    with pytest.raises(HTTPException) as exc:
        await _assess("hello")

    assert exc.value.status_code == status


@pytest.mark.asyncio
async def test_a_busy_model_is_not_loaded_a_second_time():
    loads = []

    class Model:
        async def run(self):
            await asyncio.sleep(0.01)
            return "ok"

    async def loader():
        loads.append(1)
        return Model()

    gateway = ModelGateway()
    gateway.register(name="m", model_type="test", loader_fn=loader)
    await gateway.invoke("m", "run", {})
    await asyncio.gather(gateway.invoke("m", "run", {}), gateway.invoke("m", "run", {}))

    assert len(loads) == 1


@pytest.mark.asyncio
async def test_assess_pronunciation_rejects_non_audio_upload(monkeypatch):
    monkeypatch.setattr(
        "api.routes.pronunciation.enforce_user_quota",
        AsyncMock(return_value=SimpleNamespace()),
    )

    request = MagicMock()
    request.headers = {}
    audio = UploadFile(filename="recording.wav", file=BytesIO(b"not-audio"))
    user = AuthenticatedUser(user_id="user-1", claims={})

    with pytest.raises(HTTPException) as exc:
        await assess_pronunciation(
            request,
            audio=audio,
            target_text="hello",
            current_user=user,
        )

    assert exc.value.status_code == 415
