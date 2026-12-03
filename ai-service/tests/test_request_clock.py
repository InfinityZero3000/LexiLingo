"""The handler's own clock starts after parsing and auth; this is what measures the wait before it."""

import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.core.request_clock import RequestClockMiddleware, pre_handler_ms


def test_a_handler_sees_how_long_the_request_waited_before_it_ran():
    app = FastAPI()
    app.add_middleware(RequestClockMiddleware)

    @app.get("/probe")
    async def probe(request: Request) -> dict:
        time.sleep(0.05)
        return {"waited": pre_handler_ms(request.scope, time.time())}

    waited = TestClient(app).get("/probe").json()["waited"]

    assert 45 <= waited < 1000


@pytest.mark.asyncio
async def test_only_http_scopes_are_stamped_and_the_app_is_always_called():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope)

    middleware = RequestClockMiddleware(app)
    await middleware({"type": "http"}, None, None)
    await middleware({"type": "websocket"}, None, None)
    await middleware({"type": "lifespan"}, None, None)

    assert isinstance(seen[0]["state"]["received_at"], float)
    assert "state" not in seen[1] and "state" not in seen[2]


@pytest.mark.parametrize("scope", [{}, {"state": {}}, {"state": None}, {"state": {"received_at": "now"}}])
def test_a_request_nobody_stamped_reports_nothing_instead_of_guessing(scope):
    assert pre_handler_ms(scope, time.time()) is None


def test_a_clock_that_stepped_back_never_reports_a_negative_wait():
    assert pre_handler_ms({"state": {"received_at": 100.0}}, 99.0) == 0


def test_the_stamp_is_the_outermost_middleware_of_the_real_app():
    from api.main import app

    assert app.user_middleware[0].cls is RequestClockMiddleware
