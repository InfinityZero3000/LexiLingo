"""Exercise ASGI outcomes and voice timing without invoking speech inference."""

import asyncio
import hashlib

import pytest

from api.services import production_telemetry as telemetry
from api.services.stt import duplex_turn


@pytest.mark.asyncio
@pytest.mark.parametrize("synthetic", [False, True])
async def test_ingress_binds_only_verified_actor_and_never_records_payload(monkeypatch, synthetic):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append((collection, {**telemetry.context_fields(), **fields})))

    async def app(scope, receive, send):
        telemetry.bind_actor("verified-user")
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b'event: chunk\ndata: SECRET\n\n', "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message):
        pass

    await telemetry.ProductionMeasurementMiddleware(app)({
        "type": "http", "path": "/api/v1/lexi/stream",
        "headers": [(b"x-request-id", b"perf-example" if synthetic else b"normal")],
    }, None, send)

    collection, row = rows[0]
    assert collection == "production_request_metrics"
    assert row["actor_hash"] == hashlib.sha256(b"verified-user").hexdigest()
    assert row["traffic_class"] == ("synthetic" if synthetic else "authenticated_unclassified")
    assert row["outcome"] == "success" and row["first_chunk_ms"] >= 0
    assert "SECRET" not in repr(row)
    assert telemetry.context_fields()["actor_hash"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status,body", [(429, b"quota"), (200, b"event: error\ndata: {}\n\n")])
async def test_quota_and_sse_errors_count_as_failures_even_with_http_200(monkeypatch, status, body):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append(fields))

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": status})
        await send({"type": "http.response.body", "body": body})

    async def send(message):
        pass

    await telemetry.ProductionMeasurementMiddleware(app)({"type": "http", "path": "/lexi/stream"}, None, send)
    assert rows[0]["outcome"] == "error"
    assert rows[0]["first_chunk_ms"] is None


@pytest.mark.asyncio
async def test_request_cancellation_is_recorded_and_propagated(monkeypatch):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append(fields))

    async def app(scope, receive, send):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await telemetry.ProductionMeasurementMiddleware(app)({"type": "http", "path": "/lexi/chat"}, None, None)
    assert rows[0]["outcome"] == "cancelled" and rows[0]["status_code"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [False, True])
async def test_voice_turn_reports_actual_pcm_send_or_missing_audio(monkeypatch, failed):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append((collection, fields)))

    async def llm(**kwargs):
        if failed:
            raise RuntimeError("provider failure")
        yield "Hello."

    class TTS:
        sample_rate = 16000

        async def stream(self, text):
            yield b"pcm"

    async def send(payload):
        pass

    monkeypatch.setattr(duplex_turn, "stream_llm_tokens", llm)
    await duplex_turn.DuplexTurn(send, send, TTS()).run({"session_id": "s", "turn_id": "t", "text": "SECRET"}, turn_seq=1)
    collection, row = rows[0]
    assert collection == "production_voice_metrics"
    assert row["outcome"] == ("error" if failed else "success")
    if failed:
        assert row["first_audio_ms"] is None and row["ttft_ms"] is None
    else:
        assert 0 <= row["ttft_ms"] <= row["first_audio_ms"] <= row["latency_ms"]
    assert "SECRET" not in repr(row)


def test_unknown_cache_is_not_a_cache_miss():
    from api.services.trace_cag.turn_metrics import build_turn_metrics

    row = build_turn_metrics({"error": True})
    assert row["cache_hit"] is None
    assert row["outcome"] == "error"


@pytest.mark.asyncio
async def test_bounded_queue_reports_drops_without_starting_more_tasks(monkeypatch):
    monkeypatch.setattr(telemetry, "MAX_PENDING", 0)
    before = telemetry.health["dropped"]
    telemetry.record("production_voice_metrics", {"event_type": "voice_turn"})
    assert telemetry.health["dropped"] == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("close_code,accepted", [(4401, False), (4401, True), (4429, True)])
async def test_websocket_rejection_is_counted_before_session_started(monkeypatch, close_code, accepted):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append((collection, {**telemetry.context_fields(), **fields})))

    async def app(scope, receive, send):
        if accepted:
            await send({"type": "websocket.accept"})
        if close_code == 4429:
            telemetry.bind_actor("verified-user")
            await send({"type": "websocket.send", "text": '{"type":"stt.error","code":"SERVER_BUSY"}'})
        await send({"type": "websocket.close", "code": close_code})

    async def send(message):
        pass

    await telemetry.ProductionMeasurementMiddleware(app)({"type": "websocket", "path": "/voice/stream"}, None, send)
    collection, row = rows[0]
    assert collection == "production_request_metrics"
    assert row["event_type"] == "websocket_session"
    assert row["outcome"] == "error"
    assert row["close_code"] == close_code
    assert row["accepted"] is accepted and row["session_started"] is False
    assert row["server_scope"] == "websocket_connection_lifetime"
    assert row["latency_ms"] >= 0
    if close_code == 4429:
        assert row["actor_hash"] == hashlib.sha256(b"verified-user").hexdigest()
    assert telemetry.context_fields()["actor_hash"] is None
    assert telemetry.context_fields()["traffic_class"] == "unclassified"


@pytest.mark.asyncio
@pytest.mark.parametrize("server_close", [False, True])
async def test_started_websocket_session_counts_normal_close_as_success(monkeypatch, server_close):
    rows = []
    monkeypatch.setattr(telemetry, "record", lambda collection, fields: rows.append({**telemetry.context_fields(), **fields}))

    async def app(scope, receive, send):
        telemetry.bind_actor("verified-user")
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.send", "text": '{"type":"session_started"}'})
        if server_close:
            await send({"type": "websocket.close", "code": 1000})
        else:
            assert (await receive())["type"] == "websocket.disconnect"

    async def send(message):
        pass

    async def receive():
        return {"type": "websocket.disconnect", "code": 1001}

    await telemetry.ProductionMeasurementMiddleware(app)({
        "type": "websocket", "path": "/voice/stream",
        "headers": [(b"x-request-id", b"perf-voice")],
    }, receive, send)
    row = rows[0]
    assert row["outcome"] == "success" and row["session_started"] is True
    assert row["close_code"] == (1000 if server_close else 1001)
    assert row["traffic_class"] == "synthetic"
    assert telemetry.context_fields()["actor_hash"] is None
    assert telemetry.context_fields()["traffic_class"] == "unclassified"
