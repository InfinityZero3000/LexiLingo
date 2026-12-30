"""Realtime and short-clip STT transports."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import time
import uuid
from contextlib import suppress

logger = logging.getLogger(__name__)

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.websockets import WebSocketDisconnect

from api.models.app_contract import answers, Transcription
from api.core.auth import AuthenticatedUser, _decode_backend_jwt, get_current_user
from api.core.auth_revocation import revocation_reason
from api.core.config import settings
from api.core.audit_emitter import emit_ai_audit_event
from api.core.quota_guard import (
    LLM_FREE_TIER_KEY,
    default_token_cost_for_endpoint,
    enforce_llm_quota,
    enforce_user_quota,
    refund_daily_request,
)
from api.services.stt.audio_ingest import (
    SequenceStatus,
    classify_sequence,
    parse_audio_frame,
    validate_audio_magic as _validate_audio_magic,
)
from api.services.stt.bounded_decode import AudioTooLongError, UnreadableAudioError
from api.services.stt.engines.faster_whisper import (
    TranscriptionBusyError,
)
from api.services.stt.errors import STTErrorCode, STTProtocolError
from api.services.stt.runtime import get_stt_config, get_stt_sessions
from api.services.stt.schemas import ResumeMessage, StartMessage, normalize_stt_language
from api.services.stt_service import get_stt_service

router = APIRouter()

async def _websocket_user_id(websocket: WebSocket) -> str | None:
    # Tokens must come via Authorization header only — query params appear in access logs.
    header = websocket.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    payload = _decode_backend_jwt(token) if token else None
    if not payload or payload.get("type") != "access":
        return None
    sub = payload.get("sub") if payload else None
    if not sub or await revocation_reason(token, str(sub), payload.get("iat")):
        return None
    return str(sub)


async def _ensure_duplex_session_owner(session_id: str, user_id: str) -> None:
    from api.core.database import mongodb_manager
    from api.services import lexi_turn_store

    try:
        session = await lexi_turn_store.ensure_session_owner(
            session_id,
            AuthenticatedUser(user_id=user_id, token_type="access", claims={}),
            mongodb_manager.db,
        )
        if str(session.get("user_id") or "") != user_id:
            raise HTTPException(status_code=403, detail="Session owner required")
    except HTTPException as exc:
        raise STTProtocolError(
            STTErrorCode.SESSION_NOT_FOUND, "Chat session unavailable"
        ) from exc


@router.websocket("/stream")
async def stream_audio(websocket: WebSocket):
    protocol = websocket.headers.get("sec-websocket-protocol", "")
    ticket_protocol = next(
        (item.strip() for item in protocol.split(",") if item.strip().startswith("voice.ticket.")),
        "",
    )
    ticket = ticket_protocol.removeprefix("voice.ticket.")
    if websocket.url.path.endswith("/voice/stream") and not ticket:
        await websocket.close(code=4401)
        return
    if ticket and not re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket):
        await websocket.close(code=4401)
        return
    await websocket.accept(subprotocol=ticket_protocol or None)
    send_lock = asyncio.Lock()

    async def send_json(payload):
        async with send_lock:
            await websocket.send_json(payload)

    async def send_bytes(payload: bytes):
        async with send_lock:
            await websocket.send_bytes(payload)

    origin = websocket.headers.get("origin")
    if origin and origin not in settings.ALLOWED_ORIGINS and not re.fullmatch(
        settings.CORS_ALLOW_ORIGIN_REGEX or r"(?!)",
        origin,
    ):
        await websocket.close(code=4403)
        return

    if ticket:
        from api.services.stt.voice_ticket import consume_voice_ticket

        user_id = await consume_voice_ticket(ticket)
    else:
        user_id = await _websocket_user_id(websocket)
    if not user_id:
        await send_json(
            {
                "type": "stt.error",
                "session_id": None,
                "code": STTErrorCode.INVALID_START.value,
                "message": "Authentication required",
            }
        )
        await websocket.close(code=4401)
        return
    from api.services.production_telemetry import bind_actor

    bind_actor(user_id)
    manager = get_stt_sessions()
    connection_acquired = manager.acquire_connection(user_id)
    if not connection_acquired:
        await send_json(
            {
                "type": "stt.error",
                "session_id": None,
                "code": STTErrorCode.SERVER_BUSY.value,
                "message": "Per-user WebSocket connection capacity reached",
            }
        )
        await websocket.close(code=4429)
        return
    session = None
    sender = None
    turn_task = None
    turn_seq = 0
    try:
        first = await asyncio.wait_for(
            websocket.receive_text(),
            timeout=get_stt_config().first_message_timeout_seconds,
        )
        payload = json.loads(first)
        if payload.get("type") == "start":
            message = StartMessage.model_validate(payload)
            if message.duplex and not settings.VOICE_DUPLEX_ENABLED:
                raise STTProtocolError(
                    STTErrorCode.INVALID_START, "Duplex voice is disabled"
                )
            if message.duplex:
                await _ensure_duplex_session_owner(message.session_id, user_id)
            if message.user_id and message.user_id != user_id:
                raise STTProtocolError(
                    STTErrorCode.INVALID_START, "User scope mismatch"
                )
            message.user_id = user_id
            try:
                await enforce_user_quota(
                    user_id,
                    "stt.stream",
                    token_cost=default_token_cost_for_endpoint("stt.transcribe"),
                    fail_closed=True,
                )
            except HTTPException as exc:
                raise STTProtocolError(
                    STTErrorCode.SERVER_BUSY,
                    "STT quota unavailable or exceeded",
                ) from exc
            session = await manager.create(message)
            await send_json(
                {
                    "type": "session_started",
                    "session_id": message.session_id,
                    "sample_rate": message.sample_rate,
                    "format": message.format,
                    "mode": manager.registry.status,
                }
            )
        elif payload.get("type") == "resume":
            message = ResumeMessage.model_validate(payload)
            session = manager.resume(message.session_id, message.last_seq, user_id)
            await send_json(
                {
                    "type": "session_started",
                    "session_id": message.session_id,
                    "resumed": True,
                    "server_last_seq": session.last_ack_seq,
                }
            )
            finals, responses = session.replay_snapshot()
            for final in finals:
                replay = dict(final)
                replay["replayed"] = True
                await send_json(replay)
            for response in responses:
                replay = dict(response)
                replay["replayed"] = True
                await send_json(replay)
        else:
            raise STTProtocolError(
                STTErrorCode.INVALID_START, "First message must be start or resume"
            )

        async def send_events():
            nonlocal turn_task, turn_seq
            while True:
                event = await session.event_queue.get()
                measurement_started_at = time.monotonic()
                await send_json(event)
                if event.get("type") == "stt.final" and session.start.duplex:
                    if turn_task and not turn_task.done():
                        turn_task.cancel()
                        await asyncio.gather(turn_task, return_exceptions=True)
                    charged_at = time.time()
                    try:
                        await enforce_llm_quota(
                            user_id, "voice.turn", text=str(event.get("text") or "")
                        )
                    except HTTPException as quota_exc:
                        detail = quota_exc.detail if isinstance(quota_exc.detail, dict) else {}
                        refusal = {
                            key: detail[key]
                            for key in ("reason", "retry_after")
                            if detail.get(key) is not None
                        }
                        from api.services.production_telemetry import record

                        record("production_voice_metrics", {
                            "event_type": "voice_turn", "outcome": "quota_rejected",
                            "latency_ms": (time.monotonic() - measurement_started_at) * 1000,
                            "ttft_ms": None, "first_audio_ms": None,
                            "tts_enabled": session.start.tts_enabled,
                            "server_scope": "stt_final_dequeued_to_pcm_send",
                        })
                        await send_json(
                            {
                                "type": "voice.error",
                                "session_id": session.start.session_id,
                                "turn_id": event.get("turn_id"),
                                "code": "QUOTA_EXCEEDED",
                                "message": "Voice turn quota unavailable or exceeded",
                                **refusal,
                            }
                        )
                        continue
                    from api.services.stt.duplex_turn import DuplexTurn

                    turn_seq += 1
                    from api.core.database import mongodb_manager
                    from api.services.lexi_turn_store import persist_duplex_voice_turn

                    async def persist(turn_id: str, user_text: str, assistant_text: str):
                        await persist_duplex_voice_turn(
                            mongodb_manager.db,
                            session_id=session.start.session_id,
                            user_id=user_id,
                            turn_id=turn_id,
                            user_text=user_text,
                            assistant_text=assistant_text,
                        )

                    from api.services.lexi_memory import load_memory_block

                    try:
                        memory_block = await load_memory_block(
                            mongodb_manager.db, user_id
                        )
                    except Exception:
                        # .db raises while Mongo is down; memory must not cost the turn.
                        memory_block = ""

                    from api.services.lexi_turn_store import prepare_existing_lexi_session

                    try:
                        history = await prepare_existing_lexi_session(
                            session.start.session_id,
                            AuthenticatedUser(user_id=user_id, token_type="access", claims={}),
                            mongodb_manager.db,
                        )
                    except Exception:
                        logger.warning("Voice turn runs without its history", exc_info=True)
                        history = []

                    async def run_turn(turn: DuplexTurn, final: dict, seq: int, charged: float) -> None:
                        answered = await turn.run(
                            final, turn_seq=seq, tts_enabled=session.start.tts_enabled
                        )
                        if answered is False:
                            await refund_daily_request(user_id, LLM_FREE_TIER_KEY, charged)

                    turn_task = asyncio.create_task(
                        run_turn(
                            DuplexTurn(
                                send_json,
                                send_bytes,
                                persist=persist,
                                system_extra=memory_block,
                                tts_speed=session.start.tts_speed,
                                learner_level=session.start.learner_level,
                                history=history,
                            ),
                            {**event, "_measurement_started_at": measurement_started_at},
                            turn_seq,
                            charged_at,
                        )
                    )
                if event.get("type") == "session_closed":
                    if event.get("reason") != "client_stop":
                        # The receive loop is parked in receive(); closing wakes it.
                        await websocket.close(code=1000)
                    return

        sender = asyncio.create_task(send_events())
        while not session.closed:
            incoming = await websocket.receive()
            if incoming["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(incoming.get("code", 1000))
            if session.closed:
                # A frame already on its way when the server ended the session.
                break
            if incoming.get("bytes") is not None:
                frame = parse_audio_frame(
                    incoming["bytes"],
                    sample_rate=session.start.sample_rate,
                    max_ms=get_stt_config().max_client_chunk_ms,
                )
                status, missing = classify_sequence(session.last_seq, frame.seq)
                if status == SequenceStatus.DUPLICATE:
                    await send_json(
                        {
                            "type": "ack",
                            "session_id": session.start.session_id,
                            "last_seq": session.last_ack_seq,
                            "duplicate": True,
                        }
                    )
                    continue
                if status == SequenceStatus.GAP:
                    manager.metrics.increment("stt_missing_frames", missing)
                    await send_json(
                        {
                            "type": "stt.gap",
                            "session_id": session.start.session_id,
                            "expected_seq": session.last_seq + 1,
                            "received_seq": frame.seq,
                            "missing": missing,
                        }
                    )
                if not session.enqueue(frame):
                    await send_json(
                        {
                            "type": "stt.backpressure",
                            "session_id": session.start.session_id,
                            "action": "slow_down",
                            "reason": "audio_queue_full",
                            "queue_depth": session.input_queue.qsize(),
                        }
                    )
                    continue
                await send_json(
                    {
                        "type": "ack",
                        "session_id": session.start.session_id,
                        "last_seq": frame.seq,
                        "server_ts_ms": int(time.time() * 1000),
                    }
                )
            elif incoming.get("text"):
                control = json.loads(incoming["text"])
                if control.get("type") == "stop":
                    await manager.close(session.start.session_id, "client_stop")
                    break
                if control.get("type") == "cancel_turn" and turn_task:
                    turn_task.cancel()
                    await asyncio.gather(turn_task, return_exceptions=True)
                    turn_task = None
                if control.get("type") == "ping":
                    await send_json(
                        {"type": "pong", "session_id": session.start.session_id}
                    )
        if sender:
            with suppress(asyncio.CancelledError):
                await sender
    except WebSocketDisconnect:
        if session:
            manager.mark_disconnected(session.start.session_id)
    except asyncio.TimeoutError:
        await send_json(
            {
                "type": "stt.error",
                "session_id": None,
                "code": STTErrorCode.INVALID_START.value,
                "message": "Start message timeout",
            }
        )
        await websocket.close(code=4408)
    except STTProtocolError as exc:
        if sender and not sender.done():
            sender.cancel()
            with suppress(asyncio.CancelledError):
                await sender
        await send_json(
            {
                "type": "stt.error",
                "session_id": session.start.session_id if session else None,
                "code": exc.code.value,
                "message": exc.message,
            }
        )
        if session:
            await manager.close(session.start.session_id, "error")
        await websocket.close(code=4400)
    except Exception as exc:
        if session and session.closed and isinstance(exc, RuntimeError):
            # The socket may be closed already: there is nobody left to tell.
            logger.info("Voice session %s ended while sending", session.start.session_id, exc_info=True)
            return
        logger.exception("Unhandled error in stream_audio session=%s", session.start.session_id if session else None)
        if sender and not sender.done():
            sender.cancel()
            with suppress(asyncio.CancelledError):
                await sender
        await send_json(
            {
                "type": "stt.error",
                "session_id": session.start.session_id if session else None,
                "code": STTErrorCode.INTERNAL_ERROR.value,
                "message": "Internal server error",
            }
        )
        if session:
            await manager.close(session.start.session_id, "error")
        await websocket.close(code=1011)
    finally:
        if turn_task and not turn_task.done():
            turn_task.cancel()
        if sender and not sender.done():
            sender.cancel()
        await asyncio.gather(
            *(task for task in (turn_task, sender) if task),
            return_exceptions=True,
        )
        manager.release_connection(user_id)


@router.post("/transcribe", **answers(Transcription))
async def transcribe_audio(
    request_context: Request,
    audio: UploadFile = File(...),
    language: str = "auto",
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        language = normalize_stt_language(language)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    start_time = time.time()
    request_id = request_context.headers.get("X-Request-Id") or str(uuid.uuid4())
    quota = await enforce_user_quota(
        current_user.user_id,
        "stt.transcribe",
        token_cost=default_token_cost_for_endpoint("stt.transcribe"),
        fail_closed=True,
    )
    config = get_stt_config()
    requested_suffix = os.path.splitext(audio.filename or "")[1].lower()
    suffix = (
        requested_suffix
        if requested_suffix in {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".flac"}
        else ".audio"
    )
    path = None
    total = 0
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            path = handle.name
            first_chunk = True
            while chunk := await audio.read(64 * 1024):
                total += len(chunk)
                if total > config.legacy_upload_max_bytes:
                    raise HTTPException(
                        status_code=413, detail="Audio clip exceeds upload limit"
                    )
                if first_chunk:
                    if not _validate_audio_magic(chunk[:8]):
                        raise HTTPException(
                            status_code=415, detail="Unsupported audio format"
                        )
                    first_chunk = False
                handle.write(chunk)
        try:
            result = await get_stt_service().transcribe_file(
                path, language, owner=current_user.user_id
            )
        except AudioTooLongError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        except UnreadableAudioError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except TranscriptionBusyError as exc:
            raise HTTPException(
                status_code=503, detail=str(exc), headers={"Retry-After": "30"}
            ) from exc
        await emit_ai_audit_event(
            {
                "request_id": request_id,
                "user_id": current_user.user_id,
                "endpoint": "stt.transcribe",
                "status": "success",
                "latency_ms": int((time.time() - start_time) * 1000),
                "quota": quota.model_dump() if hasattr(quota, "model_dump") else {},
            }
        )
        return {"success": True, **result, "model": "faster-whisper"}
    finally:
        if path:
            os.unlink(path)
