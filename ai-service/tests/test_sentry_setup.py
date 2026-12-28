"""Sentry starts with the locked SDK and never receives what a learner typed."""
from __future__ import annotations

import logging

import pytest
import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from api.core.sentry_setup import SENTRY_OPTIONS, init_sentry

pytestmark = pytest.mark.skipif(sentry_sdk.VERSION < "3", reason="requirements.lock pins sentry-sdk 3")


# Named, because an event quotes the source lines around the error.
TYPED = "PRIVATE"


@pytest.fixture
def sent(monkeypatch):
    items: list[bytes] = []

    class Memory(Transport):
        def capture_envelope(self, envelope) -> None:
            items.append(envelope.serialize())

    monkeypatch.setitem(SENTRY_OPTIONS, "traces_sample_rate", 1.0)
    init_sentry("http://key@127.0.0.1:1/1", "test", transport=Memory)
    yield items
    sentry_sdk.init()


def test_an_unhandled_error_carries_no_learner_text(sent):
    app = FastAPI()

    @app.post("/chat")
    async def chat(request: Request) -> None:
        typed = (await request.json())["message"]
        logging.getLogger("x").info("turn of %d letters", len(typed))
        raise RuntimeError("pipeline failed")

    client = TestClient(app, raise_server_exceptions=False)
    answer = client.post(
        f"/chat?q={TYPED}", json={"message": f"{TYPED} words"},
        headers={"Authorization": f"Bearer {TYPED}", "X-Note": TYPED}, cookies={"c": TYPED},
    )
    sentry_sdk.flush()

    assert answer.status_code == 500
    text = b"\n".join(sent).decode("utf-8", "replace")
    assert "pipeline failed" in text
    assert TYPED not in text
