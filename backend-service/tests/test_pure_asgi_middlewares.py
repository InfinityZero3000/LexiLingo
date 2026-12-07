"""The header layers are plain ASGI, so each costs a function call instead of a task and two streams."""

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app.core.logging_config import get_request_id
from app.core.middleware import (
    ForwardedProtoMiddleware,
    PrivateNetworkAccessMiddleware,
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
)


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/probe")
    async def probe(request: Request):
        return {"scheme": request.url.scheme, "state_id": request.state.request_id, "ctx_id": get_request_id()}

    @app.get("/api/v1/auth/forgot-password")
    async def forgot():
        return {"ok": True}

    @app.get("/stream")
    async def stream():
        async def body():
            for i in range(3):
                yield f"chunk{i}\n"

        return StreamingResponse(body(), media_type="text/plain")

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(ForwardedProtoMiddleware)
    app.add_middleware(PrivateNetworkAccessMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    return app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://t") as c:
        yield c


async def test_request_id_reaches_state_context_and_response(client):
    r = await client.get("/probe", headers={"X-Request-ID": "gateway-abc12345"})
    body = r.json()
    assert r.headers["x-request-id"] == "gateway-abc12345" == body["state_id"] == body["ctx_id"]


async def test_malformed_request_id_is_replaced(client):
    r = await client.get("/probe", headers={"X-Request-ID": "no spaces allowed!"})
    assert r.headers["x-request-id"] != "no spaces allowed!"
    assert len(r.headers["x-request-id"]) == 36


async def test_forwarded_proto_sets_the_scheme(client):
    assert (await client.get("/probe", headers={"X-Forwarded-Proto": "https"})).json()["scheme"] == "https"
    assert (await client.get("/probe")).json()["scheme"] == "http"


async def test_security_headers_and_no_store_paths(client):
    plain = await client.get("/probe")
    assert plain.headers["x-frame-options"] == "DENY"
    assert plain.headers["x-content-type-options"] == "nosniff"
    assert "cache-control" not in plain.headers
    assert (await client.get("/api/v1/auth/forgot-password")).headers["cache-control"] == "no-store"


async def test_private_network_header_only_when_asked(client):
    assert "access-control-allow-private-network" not in (await client.get("/probe")).headers
    asked = await client.get("/probe", headers={"Access-Control-Request-Private-Network": "true"})
    assert asked.headers["access-control-allow-private-network"] == "true"
    assert (await client.options("/probe")).headers["access-control-allow-private-network"] == "true"


async def test_streaming_bodies_pass_through_untouched(client):
    r = await client.get("/stream")
    assert r.text == "chunk0\nchunk1\nchunk2\n"
    assert r.headers["x-request-id"] and r.headers["x-frame-options"] == "DENY"


async def test_body_limit_stops_a_chunked_upload_without_content_length():
    from app.core.middleware import RequestBodyLimitMiddleware

    app = FastAPI()

    @app.post("/up")
    async def up(request: Request):
        return {"n": len(await request.body())}

    app.add_middleware(RequestBodyLimitMiddleware, limit_for=lambda _path: 10)

    async def chunks():
        for _ in range(5):
            yield b"abcd"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        too_big = await c.post("/up", content=chunks())
        small = await c.post("/up", content=b"abc")
        declared = await c.post("/up", content=b"x" * 11)
        bad_header = await c.post("/up", content=b"x", headers={"content-length": "abc"})
    assert too_big.status_code == 413
    assert small.json() == {"n": 3}
    assert declared.status_code == 413
    assert bad_header.status_code == 400
