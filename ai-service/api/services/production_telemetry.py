"""Bounded, numeric production measurements. No messages, audio or raw user IDs.

An authenticated identity is not evidence that an account is a real learner:
the exporter must join actor_hash to the backend's account eligibility snapshot.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from collections import Counter
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)
RETENTION_SECONDS = 90 * 86400
MAX_PENDING = 256
_context: ContextVar[dict | None] = ContextVar("production_measurement", default=None)
_pending: set[asyncio.Task] = set()
_indexes: set[str] = set()
health = Counter()
PROCESS_INSTANCE = uuid4().hex


def bind_actor(user_id: str) -> None:
    context = _context.get()
    if context is not None:
        context["actor_hash"] = hashlib.sha256(str(user_id).encode()).hexdigest()
        if context["traffic_class"] != "synthetic":
            context["traffic_class"] = "authenticated_unclassified"


def context_fields() -> dict[str, Any]:
    return {
        "environment": os.getenv("ENVIRONMENT", "unknown"),
        "traffic_class": "unclassified",
        "actor_hash": None,
        "process_instance": PROCESS_INSTANCE,
        "writer_health": dict(health),
        **(_context.get() or {}),
    }


async def _write(collection_name: str, doc: dict) -> None:
    try:
        from api.core.database import mongodb_manager

        async with asyncio.timeout(10):
            collection = mongodb_manager.db[collection_name]
            if collection_name not in _indexes:
                await collection.create_index("ts", expireAfterSeconds=RETENTION_SECONDS)
                _indexes.add(collection_name)
            await collection.insert_one(doc)
        health["written"] += 1
    except Exception as exc:
        health["write_failed"] += 1
        logger.warning("Production measurement write failed: %s", type(exc).__name__)


def record(collection_name: str, fields: dict) -> None:
    health["attempted"] += 1
    if len(_pending) >= MAX_PENDING:
        health["dropped"] += 1
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        health["dropped"] += 1
        return
    doc = {"ts": datetime.now(UTC), "schema_version": 1, **context_fields(), **fields}
    task = loop.create_task(_write(collection_name, doc))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


async def flush(timeout: float = 5.0) -> None:
    if _pending:
        _, pending = await asyncio.wait(tuple(_pending), timeout=timeout)
        for task in pending:
            task.cancel()
        if pending:
            health["dropped"] += len(pending)
            await asyncio.gather(*pending, return_exceptions=True)


class ProductionMeasurementMiddleware:
    """Ingress denominator includes failed HTTP requests and interrupted SSE.

    Latencies end at ASGI send, not network arrival or audio playback. Only
    known product endpoints are recorded; paths and bodies are never stored.
    """

    ENDPOINTS = {
        "/lexi/chat": "lexi.chat", "/lexi/stream": "lexi.stream",
        "/stt/transcribe": "stt.transcribe", "/tts/synthesize": "tts.synthesize",
        "/voice/stream": "voice.stream", "/stt/stream": "stt.stream",
    }

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope, receive, send):
        endpoint = next((name for suffix, name in self.ENDPOINTS.items()
                         if scope.get("path", "").endswith(suffix)), None)
        if scope["type"] not in {"http", "websocket"} or endpoint is None:
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        synthetic = headers.get(b"x-request-id", b"").lower().startswith(b"perf-")
        token = _context.set({"traffic_class": "synthetic" if synthetic else "unclassified", "actor_hash": None})
        started = time.monotonic()
        status, first_chunk, completed, stream_error = None, None, False, False
        accepted, session_started, close_code = False, False, None
        outcome = "error"

        async def measured_send(message):
            nonlocal status, first_chunk, completed, stream_error, accepted, session_started, close_code
            await send(message)
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                body = message.get("body", b"")
                if b"event: chunk\n" in body and first_chunk is None:
                    first_chunk = (time.monotonic() - started) * 1000
                if b"event: error\n" in body:
                    stream_error = True
                if not message.get("more_body", False):
                    completed = True
            elif message["type"] == "websocket.accept":
                accepted = True
            elif message["type"] == "websocket.close":
                close_code = message.get("code", 1000)
            elif message["type"] == "websocket.send" and message.get("text"):
                try:
                    event = json.loads(message["text"])
                    if isinstance(event, dict):
                        session_started |= event.get("type") == "session_started"
                        stream_error |= event.get("type") in {"stt.error", "voice.error"}
                except (ValueError, TypeError):
                    pass

        async def measured_receive():
            nonlocal close_code
            message = await receive()
            if message["type"] == "websocket.disconnect":
                close_code = message.get("code", 1000)
            return message

        try:
            await self.app(scope, measured_receive, measured_send)
            if scope["type"] == "websocket":
                outcome = "success" if session_started and close_code in {1000, 1001} and not stream_error else "error"
            else:
                outcome = "success" if completed and status is not None and status < 400 and not stream_error else "error"
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            if scope["type"] == "http":
                record("production_request_metrics", {
                    "event_type": "http_request", "endpoint": endpoint,
                    "status_code": status, "outcome": outcome,
                    "latency_ms": (time.monotonic() - started) * 1000,
                    "first_chunk_ms": first_chunk,
                    "server_scope": "asgi_request_to_response_send",
                })
            else:
                record("production_request_metrics", {
                    "event_type": "websocket_session", "endpoint": endpoint,
                    "outcome": outcome, "accepted": accepted, "session_started": session_started,
                    "close_code": close_code, "latency_ms": (time.monotonic() - started) * 1000,
                    "server_scope": "websocket_connection_lifetime",
                })
            _context.reset(token)
