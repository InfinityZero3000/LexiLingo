import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.middleware import RequestIDMiddleware


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIDMiddleware)

    @app.get("/ping")
    async def ping() -> dict:
        return {"ok": True}

    return app


async def _get(headers: dict[str, str]):
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        return await client.get("/ping", headers=headers)


@pytest.mark.asyncio
async def test_well_formed_incoming_id_is_kept():
    response = await _get({"X-Request-ID": "perf-run1-vu042-0007"})
    assert response.headers["X-Request-ID"] == "perf-run1-vu042-0007"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["short", "has space in it", "x" * 65, "line\\nbreak-id", "semi;colon-12345"])
async def test_malformed_incoming_id_is_replaced(bad):
    response = await _get({"X-Request-ID": bad})
    assert response.headers["X-Request-ID"] != bad
    assert len(response.headers["X-Request-ID"]) == 36


@pytest.mark.asyncio
async def test_missing_id_is_generated():
    response = await _get({})
    assert len(response.headers["X-Request-ID"]) == 36
