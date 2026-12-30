from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections.abc import Awaitable, Callable

import numpy as np
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from api.services.model_gateway import ModelGateway, get_gateway
from api.services.stt.audio_ingest import validate_audio_magic
from api.services.stt.bounded_decode import AudioTooLongError, decode_bounded
from api.services.stt.schemas import VerificationResult

logger = logging.getLogger(__name__)

_UPLOAD_MAX_BYTES = int(
    os.getenv(
        "PRONUNCIATION_UPLOAD_MAX_BYTES",
        os.getenv("STT_LEGACY_UPLOAD_MAX_BYTES", str(10 * 1024 * 1024)),
    )
)
_MAX_SECONDS = 30
# The host has two vCPUs, so short clips share one transcription slot.
_ONE_AT_A_TIME = asyncio.Lock()
_SLOT_WAIT_SECONDS = float(os.getenv("STT_CLIP_SLOT_WAIT_SECONDS", "15"))


class AudioClipError(Exception):
    def __init__(self, reason: str, http_status: int, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.http_status = http_status


def decode_audio_file(path: str) -> tuple[np.ndarray, int]:
    try:
        return decode_bounded(path, _MAX_SECONDS), 16000
    except AudioTooLongError:
        raise
    except Exception:
        logger.debug("Falling back to scipy WAV decoder", exc_info=True)

    try:
        from scipy.io import wavfile

        sample_rate, audio = wavfile.read(path)
    except Exception as exc:
        raise ValueError("Unsupported or unreadable audio file") from exc

    if audio.ndim > 1:
        audio = audio.mean(axis=1)

    audio = audio.astype(np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 1.0:
        audio = audio / peak

    return audio, int(sample_rate)


async def transcribe_short_clip(
    audio: UploadFile,
    *,
    decode_audio: Callable[[str], tuple[np.ndarray, int]] = decode_audio_file,
    gateway_loader: Callable[[], Awaitable[ModelGateway]] = get_gateway,
    reject_silence: bool = False,
) -> tuple[VerificationResult, int]:
    tmp_path = ""
    try:
        requested_suffix = os.path.splitext(audio.filename or "")[1].lower()
        suffix = (
            requested_suffix
            if requested_suffix in {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".flac"}
            else ".wav"
        )
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            first_chunk = True
            total = 0
            while chunk := await audio.read(64 * 1024):
                total += len(chunk)
                if total > _UPLOAD_MAX_BYTES:
                    raise AudioClipError(
                        "upload_too_large", 413, "Audio clip exceeds upload limit"
                    )
                if first_chunk:
                    if not validate_audio_magic(chunk[:8]):
                        raise AudioClipError(
                            "unsupported_audio", 415, "Unsupported audio format"
                        )
                    first_chunk = False
                tmp.write(chunk)
            if total == 0:
                raise AudioClipError("silence", 400, "Audio file is empty")

        try:
            waveform, sample_rate = await run_in_threadpool(decode_audio, tmp_path)
        except AudioTooLongError as exc:
            raise AudioClipError("too_long", 413, "Audio clip is too long") from exc
        if len(waveform) > _MAX_SECONDS * sample_rate:
            raise AudioClipError("too_long", 413, "Audio clip is too long")
        if reject_silence and not np.any(waveform):
            raise AudioClipError("silence", 400, "Audio clip contains silence")
        gateway = await gateway_loader()
        try:
            await asyncio.wait_for(_ONE_AT_A_TIME.acquire(), _SLOT_WAIT_SECONDS)
        except asyncio.TimeoutError as exc:
            raise AudioClipError(
                "timeout", 503, "Pronunciation check is busy, please try again"
            ) from exc
        try:
            response = await gateway.invoke(
                "pronunciation",
                "transcribe_path",
                {"path": tmp_path, "language": "en"},
                timeout=45,
            )
        finally:
            _ONE_AT_A_TIME.release()
        if not response["success"]:
            error = response["error"]
            logger.error("Pronunciation transcription failed: %s", error)
            reason = "timeout" if error.startswith("Timeout after ") else "stt_unavailable"
            raise AudioClipError(
                reason, 503, "Pronunciation check is unavailable, please try again"
            )
        return response["data"], int(response["latency_ms"])
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
