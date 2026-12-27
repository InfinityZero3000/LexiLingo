import asyncio
import threading
from types import SimpleNamespace

import pytest

from api.services.stt.engines import faster_whisper
from api.services.stt.engines.faster_whisper import (
    AudioTooLongError,
    FasterWhisperVerifier,
    TranscriptionBusyError,
)


def test_verifier_drops_high_no_speech_segments():
    verifier = FasterWhisperVerifier("base.en", "cpu", "int8")
    verifier._model = SimpleNamespace(
        transcribe=lambda *args, **kwargs: (
            [
                SimpleNamespace(
                    text="You",
                    start=0.0,
                    end=1.0,
                    avg_logprob=-0.1,
                    no_speech_prob=0.95,
                )
            ],
            SimpleNamespace(language="en"),
        )
    )
    result = verifier._transcribe_path("unused.wav", "en", 0)
    assert result.text == ""
    assert result.confidence == 0.0


def _verifier(duration=1.0, segments=()):
    verifier = FasterWhisperVerifier("base.en", "cpu", "int8")
    verifier._model = SimpleNamespace(
        transcribe=lambda *args, **kwargs: (
            segments,
            SimpleNamespace(language="en", duration=duration),
        )
    )
    return verifier


@pytest.mark.asyncio
async def test_a_file_over_the_length_cap_is_refused_before_decoding():
    def _segments():
        raise AssertionError("decoded a refused file")
        yield

    with pytest.raises(AudioTooLongError):
        await _verifier(faster_whisper.MAX_FILE_SECONDS + 1, _segments()).transcribe_path(
            "unused.wav", "en"
        )


@pytest.mark.asyncio
async def test_a_file_past_its_deadline_stops_and_frees_the_slot(monkeypatch):
    monkeypatch.setattr(faster_whisper, "FILE_DEADLINE_SECONDS", -1.0)
    verifier = _verifier(segments=[SimpleNamespace(text="x")])
    for _ in range(faster_whisper.MAX_CONCURRENT_FILES + 1):
        with pytest.raises(TranscriptionBusyError):
            await verifier.transcribe_path("unused.wav", "en")


@pytest.mark.asyncio
async def test_a_cancelled_request_holds_its_slot_until_the_thread_ends(monkeypatch):
    monkeypatch.setattr(faster_whisper, "FILE_SLOT_WAIT_SECONDS", 0.05)
    gate = threading.Event()

    def _segments():
        gate.wait(5)
        return
        yield

    verifier = _verifier(segments=_segments())
    verifier._model.transcribe = lambda *a, **k: (
        _segments(), SimpleNamespace(language="en", duration=1.0)
    )
    running = [
        asyncio.create_task(verifier.transcribe_path("unused.wav", "en"))
        for _ in range(faster_whisper.MAX_CONCURRENT_FILES)
    ]
    await asyncio.sleep(0.05)
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)

    with pytest.raises(TranscriptionBusyError):
        await verifier.transcribe_path("unused.wav", "en")

    gate.set()
    monkeypatch.setattr(faster_whisper, "FILE_SLOT_WAIT_SECONDS", 5.0)
    assert (await verifier.transcribe_path("unused.wav", "en")).text == ""
