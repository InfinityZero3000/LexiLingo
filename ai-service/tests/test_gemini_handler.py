"""The Gemini fallback of the gateway, against replies shaped like generateContent's."""
import json

import httpx
import pytest

from api.services.handlers import gemini_handler
from api.services.handlers.gemini_handler import GeminiConfig, GeminiHandler


def _reply(*parts, finish="STOP"):
    return {"candidates": [{"content": {"role": "model", "parts": list(parts)}, "finishReason": finish}]}


async def _ask(monkeypatch, body, status=200, **chat):
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        gemini_handler.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(answer), **kw)
    )
    handler = GeminiHandler(GeminiConfig(api_key="secret-key", model="gemini-test"))
    messages = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}, {"role": "user", "content": "Go on"}]
    return await handler.chat(messages, **chat), seen


@pytest.mark.asyncio
async def test_answers_and_keeps_the_key_out_of_the_url(monkeypatch):
    text, seen = await _ask(
        monkeypatch,
        _reply({"text": "thinking", "thought": True}, {"text": " Sure, "}, {"text": "go on. "}),
        system_prompt="Be kind", temperature=0.0, max_tokens=50,
    )
    assert text == "Sure, go on."
    assert seen[0].url.path == "/v1beta/models/gemini-test:generateContent"
    assert "secret-key" not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == "secret-key"
    sent = json.loads(seen[0].content)
    assert sent["contents"][0]["parts"][0]["text"] == "User: Hi\nAssistant: Hello\nUser: Go on\n"
    assert sent["systemInstruction"]["parts"][0]["text"] == "Be kind"
    assert sent["generationConfig"]["temperature"] == 0.0
    assert sent["generationConfig"]["maxOutputTokens"] == 50


@pytest.mark.asyncio
@pytest.mark.parametrize("body, status, message", [
    ({"promptFeedback": {"blockReason": "SAFETY"}}, 200, "SAFETY"),
    ({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"role": "model"}}]}, 200, "MAX_TOKENS"),
    ({"error": {"code": 429}}, 429, "429"),
])
async def test_no_answer_is_an_error_not_an_empty_reply(monkeypatch, body, status, message):
    with pytest.raises(Exception, match=message):
        await _ask(monkeypatch, body, status)


@pytest.mark.asyncio
async def test_without_a_key_it_does_not_load(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert await GeminiHandler().load() is False


def test_the_configured_model_is_used(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-9-flash")
    assert GeminiHandler().config.model == "gemini-9-flash"
