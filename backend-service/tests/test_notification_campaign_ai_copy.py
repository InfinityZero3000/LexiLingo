"""AI copy for campaigns must reach the ai-service route, and say so when it does not."""

from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.tasks import notification_campaign as task

SEGMENT = SimpleNamespace(audience_size=3)
CONFIG = {"content": {"title": "Hi", "body": "Come back"}, "audience": {}}


def _client(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        task.httpx, "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )


@pytest.mark.parametrize("base", ["http://ai-service:8001/api/v1", "http://ai-service:8001/api/v1/", "http://ai-service:8001"])
async def test_the_request_goes_to_the_route_ai_service_serves(monkeypatch, base):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"best_variant": {"title": "T", "body": "B"}, "generation_skipped": False})

    monkeypatch.setattr(settings, "AI_SERVICE_URL", base)
    _client(monkeypatch, handler)

    assert await task._fetch_ai_copy(CONFIG, SEGMENT) == {"title": "T", "body": "B"}
    assert seen == ["http://ai-service:8001/api/notification-agent/generate-content"]


@pytest.mark.parametrize("response", [
    httpx.Response(404),
    httpx.Response(200, json={"best_variant": {"title": "Hi", "body": "Come back"}, "generation_skipped": True}),
])
async def test_no_new_copy_is_reported_as_none(monkeypatch, response):
    _client(monkeypatch, lambda _request: response)
    assert await task._fetch_ai_copy(CONFIG, SEGMENT) is None
