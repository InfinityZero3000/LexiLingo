import asyncio
import threading
import tracemalloc
import wave
from types import SimpleNamespace
from unittest.mock import Mock

import av
import numpy as np
import pytest

from api.services.stt import bounded_decode
from api.services.stt.engines import faster_whisper
from api.services.stt.bounded_decode import AudioTooLongError
from api.services.stt.engines.faster_whisper import (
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


@pytest.fixture(autouse=True)
def _no_real_file(monkeypatch):
    monkeypatch.setattr(faster_whisper, "decode_bounded", lambda path, seconds: path)


@pytest.mark.asyncio
async def test_a_file_over_the_length_cap_never_reaches_the_model(monkeypatch, tmp_path):
    monkeypatch.setattr(faster_whisper, "decode_bounded", bounded_decode.decode_bounded)
    monkeypatch.setattr(faster_whisper, "MAX_FILE_SECONDS", 2.0)
    verifier = _verifier()
    verifier._model.transcribe = Mock(side_effect=AssertionError("model saw a refused file"))
    with pytest.raises(AudioTooLongError):
        await verifier.transcribe_path(_silence(tmp_path / "long.flac", seconds=3), "en")


def _silence(path, *, seconds: int, rate: int = 16000) -> str:
    with av.open(str(path), "w") as out:
        stream = out.add_stream("flac", rate=rate, layout="mono")
        block = np.zeros((1, rate), dtype=np.int16)
        for _ in range(seconds):
            frame = av.AudioFrame.from_ndarray(block, format="s16", layout="mono")
            frame.sample_rate = rate
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return str(path)


def test_hours_of_compressed_silence_are_refused_early(tmp_path):
    path = _silence(tmp_path / "bomb.flac", seconds=3 * 3600)
    tracemalloc.start()
    with pytest.raises(AudioTooLongError):
        bounded_decode.decode_bounded(path, 60)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 20_000_000


def test_a_tiny_sample_rate_cannot_blow_up_the_resampled_audio(tmp_path):
    path = tmp_path / "slow.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(1)
        wav.writeframes(b"\0\0" * 5000)
    with pytest.raises(AudioTooLongError):
        bounded_decode.decode_bounded(str(path), 900)


def test_bounded_decode_matches_the_library_decoder(tmp_path):
    from faster_whisper.audio import decode_audio

    path = tmp_path / "tone.wav"
    tone = (np.sin(np.arange(44100 * 2) / 20) * 12000).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(44100)
        wav.writeframes(tone.tobytes())
    ours, theirs = bounded_decode.decode_bounded(str(path), 30), decode_audio(str(path))
    assert abs(len(ours) - len(theirs)) <= 16
    n = min(len(ours), len(theirs))
    assert np.abs(ours[:n] - theirs[:n]).max() < 0.01


@pytest.mark.asyncio
async def test_one_user_cannot_hold_every_slot_and_clips_keep_theirs(monkeypatch):
    monkeypatch.setattr(faster_whisper, "FILE_SLOT_WAIT_SECONDS", 0.05)
    gate = threading.Event()
    verifier = _verifier()

    def _transcribe(source, **_):
        if source == "long":
            gate.wait(5)
        return [], SimpleNamespace(language="en")

    verifier._model.transcribe = _transcribe
    running = [asyncio.create_task(verifier.transcribe_path("long", "en", owner=o)) for o in "ab"]
    await asyncio.sleep(0.05)
    try:
        with pytest.raises(TranscriptionBusyError, match="previous"):
            await verifier.transcribe_path("long", "en", owner="a")
        with pytest.raises(TranscriptionBusyError, match="busy"):
            await verifier.transcribe_path("long", "en", owner="c")
        assert (await verifier.transcribe_path("clip", "en", short_clip=True)).text == ""
    finally:
        gate.set()
        await asyncio.gather(*running)
    assert (await verifier.transcribe_path("clip", "en", owner="a")).text == ""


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
