"""Pronunciation practice: transcribe a short clip on this server and compare it with the target."""

from __future__ import annotations

import logging
import re
import time
import uuid
from difflib import SequenceMatcher

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from api.core.error_text import error_message
from api.models.app_contract import answers, PronunciationAssessment
from api.core.auth import AuthenticatedUser, get_current_user
from api.core.audit_emitter import emit_ai_audit_event
from api.core.quota_guard import default_token_cost_for_endpoint, enforce_user_quota
from api.services.model_gateway import get_gateway
from api.services.short_clip_stt import (
    AudioClipError,
    decode_audio_file as _decode_audio_file,
    transcribe_short_clip,
)

router = APIRouter()
logger = logging.getLogger(__name__)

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


@router.post(
    "/assess-pronunciation",
    **answers(PronunciationAssessment),
    summary="Assess pronunciation",
    description="Upload audio and a target word or phrase to receive pronunciation feedback.",
)
async def assess_pronunciation(
    request_context: Request,
    audio: UploadFile = File(...),
    target_text: str = Form(..., min_length=1, max_length=500),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, object]:
    start_time = time.time()
    request_id = request_context.headers.get("X-Request-Id") or str(uuid.uuid4())

    try:
        quota = await enforce_user_quota(
            current_user.user_id,
            "stt.assess_pronunciation",
            token_cost=default_token_cost_for_endpoint("stt.transcribe"),
            fail_closed=True,
        )

        heard, latency_ms = await transcribe_short_clip(
            audio, decode_audio=_decode_audio_file, gateway_loader=get_gateway
        )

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
            "duration_ms": latency_ms,
        }
    except AudioClipError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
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
                "error": error_message(exc),
                "latency_ms": int((time.time() - start_time) * 1000),
            }
        )
        raise HTTPException(status_code=500, detail=error_message(exc)) from exc
