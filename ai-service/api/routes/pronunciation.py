"""Pronunciation practice: transcribe a short clip on this server and compare it with the target."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import time
import uuid
from difflib import SequenceMatcher
from typing import Tuple

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from api.core.auth import AuthenticatedUser, get_current_user
from api.core.audit_emitter import emit_ai_audit_event
from api.core.quota_guard import default_token_cost_for_endpoint, enforce_user_quota
from api.routes.stt import _validate_audio_magic
from api.services.model_gateway import get_gateway

router = APIRouter()
logger = logging.getLogger(__name__)

_UPLOAD_MAX_BYTES = int(
    os.getenv(
        "PRONUNCIATION_UPLOAD_MAX_BYTES",
        os.getenv("STT_LEGACY_UPLOAD_MAX_BYTES", str(10 * 1024 * 1024)),
    )
)
_MAX_SECONDS = 30
# The box has 2 vCPUs for the whole AI service; clips wait their turn.
_ONE_AT_A_TIME = asyncio.Lock()
_NUMBER_WORDS = {
    str(number): word
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
}
# The small model mishears "ship" as a swear word; never print one back to a learner.
_NOT_SHOWN = {"shit", "fuck", "fucking", "bitch", "cunt", "dick"}


def _words(text: str) -> list[str]:
    return [_NUMBER_WORDS.get(word, word) for word in re.findall(r"[a-z0-9']+", text.lower())]


def score_pronunciation(heard: str, target: str, confidence: float) -> float:
    """0-100: 80 or more only when the whole target was heard; a wrong single word stays below 60."""
    said, wanted = _words(heard), _words(target)
    if not said or not wanted:
        return 0.0
    if f" {' '.join(wanted)} " in f" {' '.join(said)} ":
        return round(80 + 20 * min(1.0, confidence / 0.6), 1)
    if len(wanted) == 1:
        return round(59 * SequenceMatcher(None, " ".join(said), wanted[0]).ratio(), 1)
    return round(79 * SequenceMatcher(None, said, wanted).ratio(), 1)


def _decode_audio_file(path: str) -> Tuple[np.ndarray, int]:
    """Decode uploaded audio into mono float32 waveform."""
    try:
        from faster_whisper.audio import decode_audio

        return decode_audio(path, sampling_rate=16000), 16000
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


@router.post(
    "/assess-pronunciation",
    summary="Assess pronunciation",
    description="Upload audio and a target word or phrase to receive pronunciation feedback.",
)
async def assess_pronunciation(
    request_context: Request,
    audio: UploadFile = File(...),
    target_text: str = Form(..., min_length=1, max_length=500),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    start_time = time.time()
    request_id = request_context.headers.get("X-Request-Id") or str(uuid.uuid4())
    tmp_path = ""

    try:
        quota = await enforce_user_quota(
            current_user.user_id,
            "stt.assess_pronunciation",
            token_cost=default_token_cost_for_endpoint("stt.transcribe"),
            fail_closed=True,
        )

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
                    raise HTTPException(
                        status_code=413, detail="Audio clip exceeds upload limit"
                    )
                if first_chunk:
                    if not _validate_audio_magic(chunk[:8]):
                        raise HTTPException(
                            status_code=415, detail="Unsupported audio format"
                        )
                    first_chunk = False
                tmp.write(chunk)
            if total == 0:
                raise HTTPException(status_code=400, detail="Audio file is empty")

        waveform, sample_rate = await run_in_threadpool(_decode_audio_file, tmp_path)
        if len(waveform) > _MAX_SECONDS * sample_rate:
            raise HTTPException(status_code=413, detail="Audio clip is too long")
        gateway = await get_gateway()
        async with _ONE_AT_A_TIME:
            response = await gateway.invoke(
                "pronunciation",
                "transcribe_path",
                {"path": tmp_path, "language": "en"},
                timeout=45,
            )
        if not response["success"]:
            logger.error("Pronunciation transcription failed: %s", response["error"])
            raise HTTPException(
                status_code=503,
                detail="Pronunciation check is unavailable, please try again",
            )
        heard = response["data"]

        await emit_ai_audit_event(
            {
                "request_id": request_id,
                "user_id": current_user.user_id,
                "endpoint": "stt.assess_pronunciation",
                "status": "success",
                "latency_ms": int((time.time() - start_time) * 1000),
                "quota": {
                    "rpm_used": quota.rpm_used,
                    "rpm_limit": quota.rpm_limit,
                    "rpd_used": quota.rpd_used,
                    "rpd_limit": quota.rpd_limit,
                    "tpm_used": quota.tpm_used,
                    "tpm_limit": quota.tpm_limit,
                    "tpd_used": quota.tpd_used,
                    "tpd_limit": quota.tpd_limit,
                },
            }
        )

        hidden = _NOT_SHOWN.intersection(_words(heard.text)) - set(_words(target_text))
        return {
            "success": True,
            "target_text": target_text,
            "overall_score": score_pronunciation(heard.text, target_text, heard.confidence),
            "transcription": "" if hidden else heard.text,
            "phoneme_scores": {},
            "errors": [],
            "duration_ms": int(response["latency_ms"]),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Pronunciation assessment error: %s", exc, exc_info=True)
        await emit_ai_audit_event(
            {
                "request_id": request_id,
                "user_id": current_user.user_id,
                "endpoint": "stt.assess_pronunciation",
                "status": "error",
                "error": str(exc),
                "latency_ms": int((time.time() - start_time) * 1000),
            }
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
