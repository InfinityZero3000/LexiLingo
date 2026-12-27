"""Shared Faster-Whisper verifier and degraded primary adapter."""

from __future__ import annotations

import asyncio
import math
import os
import tempfile
import time
import wave
from pathlib import Path

from api.services.stt.bounded_decode import AudioTooLongError, decode_bounded
from api.services.stt.schemas import AudioSegment, PrimaryResult, VerificationResult

# Uploaded files share the vCPUs with chat. Podcast transcripts use this path too, so the
# length cap is minutes; the deadline stays under the backend client's 120 s timeout.
MAX_FILE_SECONDS = float(os.getenv("STT_FILE_MAX_SECONDS", "900"))
FILE_DEADLINE_SECONDS = float(os.getenv("STT_FILE_DEADLINE_SECONDS", "100"))
FILE_SLOT_WAIT_SECONDS = float(os.getenv("STT_FILE_SLOT_WAIT_SECONDS", "15"))
MAX_CONCURRENT_FILES = 2


class TranscriptionBusyError(RuntimeError):
    pass


class FasterWhisperVerifier:
    def __init__(
        self,
        model_name: str,
        device: str,
        compute_type: str,
        beam_size: int = 1,
        download_root: str | None = None,
    ):
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.beam_size = beam_size
        self.download_root = download_root
        self._model = None
        self._load_lock = asyncio.Lock()
        self._file_slots = asyncio.Semaphore(MAX_CONCURRENT_FILES)
        # Learners wait on a clip; long files must not use up its slot.
        self._clip_slot = asyncio.Semaphore(1)
        self._owners: set[str] = set()

    async def load(self) -> None:
        if self._model is not None:
            return
        async with self._load_lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            self._model = await asyncio.to_thread(
                WhisperModel,
                self.model_name,
                device=self.device,
                compute_type=self.compute_type,
                download_root=self.download_root,
            )

    async def verify(self, audio: AudioSegment, language: str) -> VerificationResult:
        await self.load()
        return await asyncio.to_thread(self._transcribe, audio, language)

    async def transcribe_path(
        self, path: str, language: str, *, short_clip: bool = False, owner: str | None = None
    ) -> VerificationResult:
        await self.load()
        slots = self._clip_slot if short_clip else self._file_slots
        if owner in self._owners:
            raise TranscriptionBusyError("Your previous recording is still being transcribed")
        if owner:
            self._owners.add(owner)
        try:
            await asyncio.wait_for(slots.acquire(), FILE_SLOT_WAIT_SECONDS)
        except asyncio.CancelledError:
            self._owners.discard(owner)
            raise
        except asyncio.TimeoutError as exc:
            self._owners.discard(owner)
            raise TranscriptionBusyError("Transcription is busy") from exc
        worker = asyncio.create_task(
            asyncio.to_thread(
                self._transcribe_path,
                path,
                language,
                0,
                max_seconds=MAX_FILE_SECONDS,
                deadline=time.monotonic() + FILE_DEADLINE_SECONDS,
            )
        )
        # A cancelled request cannot stop the thread, so the slot follows the thread.
        worker.add_done_callback(lambda done: self._release_slot(slots, owner, done))
        return await asyncio.shield(worker)

    def _release_slot(
        self, slots: asyncio.Semaphore, owner: str | None, worker: asyncio.Task
    ) -> None:
        slots.release()
        self._owners.discard(owner)
        if not worker.cancelled():
            worker.exception()

    def _transcribe(self, audio: AudioSegment, language: str) -> VerificationResult:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            path = Path(handle.name)
        try:
            with wave.open(str(path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(audio.pcm16)
            return self._transcribe_path(str(path), language, audio.start_ms)
        finally:
            path.unlink(missing_ok=True)

    def _transcribe_path(
        self,
        path: str,
        language: str,
        offset_ms: int,
        *,
        max_seconds: float | None = None,
        deadline: float | None = None,
    ) -> VerificationResult:
        requested_language = None if language == "auto" else language
        # The model decodes a whole file before it reports the length, so an upload is decoded here.
        source = path if max_seconds is None else decode_bounded(path, max_seconds)
        segments, info = self._model.transcribe(
            source,
            language=requested_language,
            beam_size=self.beam_size,
            word_timestamps=True,
            vad_filter=False,
        )
        rows = []
        text = []
        probabilities = []
        # Segments are decoded lazily: stopping the loop stops the work.
        for segment in segments:
            if deadline is not None and time.monotonic() > deadline:
                raise TranscriptionBusyError("Transcription took too long")
            segment_text = segment.text.strip()
            no_speech_probability = float(
                getattr(segment, "no_speech_prob", 0.0) or 0.0
            )
            if no_speech_probability >= 0.6:
                continue
            if segment_text:
                text.append(segment_text)
            probability = math.exp(segment.avg_logprob) * (1.0 - no_speech_probability)
            probability = min(1.0, max(0.0, probability))
            probabilities.append(probability)
            rows.append(
                {
                    "text": segment_text,
                    "start_ms": int(segment.start * 1000) + offset_ms,
                    "end_ms": int(segment.end * 1000) + offset_ms,
                    "confidence": probability,
                }
            )
        confidence = sum(probabilities) / len(probabilities) if probabilities else 0.0
        return VerificationResult(
            text=" ".join(text),
            confidence=confidence,
            confidence_source="exp_avg_logprob",
            language=getattr(info, "language", language),
            source="faster-whisper",
            segments=rows,
        )

    async def close(self) -> None:
        self._model = None


class WhisperChunkSession:
    """Degraded primary session; emits final results only."""

    def __init__(self, verifier: FasterWhisperVerifier, language: str):
        self.verifier = verifier
        self.language = language

    async def push_audio(self, pcm16: bytes, start_ms: int, end_ms: int):
        return None

    async def finalize(self, audio: AudioSegment) -> PrimaryResult:
        result = await self.verifier.verify(audio, self.language)
        return PrimaryResult(**result.model_dump(exclude={"segments"}))

    async def close(self) -> None:
        return None


class WhisperChunkPrimary:
    def __init__(self, verifier: FasterWhisperVerifier):
        self.verifier = verifier

    async def load(self) -> None:
        await self.verifier.load()

    async def create_session(self, language: str) -> WhisperChunkSession:
        await self.load()
        return WhisperChunkSession(self.verifier, language)

    async def close(self) -> None:
        return None
