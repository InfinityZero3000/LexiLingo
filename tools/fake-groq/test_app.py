import json

import pytest
from httpx import ASGITransport, AsyncClient

import app as fake


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(fake, "TTFT_MS_MIN", 1)
    monkeypatch.setattr(fake, "TTFT_MS_MAX", 2)
    monkeypatch.setattr(fake, "TOKENS_PER_SECOND", 10000)
    monkeypatch.setattr(fake, "REPLY_TOKENS", 5)
    monkeypatch.setattr(fake, "RATE_429", 0)
    monkeypatch.setattr(fake, "RATE_5XX", 0)


def _client():
    return AsyncClient(transport=ASGITransport(app=fake.app), base_url="http://t")


@pytest.mark.asyncio
async def test_streams_openai_style_sse_ending_with_done():
    async with _client() as c:
        r = await c.post("/openai/v1/chat/completions", json={"model": "m", "stream": True, "messages": []})
    lines = [x for x in r.text.split("\n\n") if x]
    assert lines[-1] == "data: [DONE]"
    deltas = [json.loads(x[6:])["choices"][0]["delta"] for x in lines[:-1]]
    assert "".join(d.get("content", "") for d in deltas).count(" ") == 4


@pytest.mark.asyncio
async def test_non_streaming_returns_usage():
    async with _client() as c:
        r = await c.post("/openai/v1/chat/completions", json={"model": "m", "messages": []})
    body = r.json()
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["usage"]["total_tokens"] > 0


@pytest.mark.asyncio
async def test_json_mode_returns_parsable_json():
    async with _client() as c:
        r = await c.post("/openai/v1/chat/completions", json={"model": "m", "response_format": {"type": "json_object"}, "messages": []})
    assert json.loads(r.json()["choices"][0]["message"]["content"]) == {}


@pytest.mark.asyncio
async def test_error_injection(monkeypatch):
    monkeypatch.setattr(fake, "RATE_429", 1.0)
    async with _client() as c:
        r = await c.post("/openai/v1/chat/completions", json={"model": "m", "messages": []})
    assert r.status_code == 429 and r.headers["retry-after"] == "1"
