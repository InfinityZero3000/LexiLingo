from unittest.mock import AsyncMock, MagicMock

import pytest


@pytest.mark.asyncio
async def test_translate_word_sends_admin_key(monkeypatch):
    from app.clients.ai_service_client import AIServiceClient

    monkeypatch.setenv("AI_ADMIN_API_KEY", "secret")

    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"translation": "xin chao"}

    http = AsyncMock()
    http.get = AsyncMock(return_value=response)

    result = await AIServiceClient(
        base_url="http://ai.test/api/v1",
        client=http,
    ).translate_word(word="hello", lang="vi")

    assert result["translation"] == "xin chao"
    http.get.assert_awaited_once()
    assert http.get.call_args.kwargs["headers"] == {"X-Admin-Key": "secret"}


@pytest.mark.asyncio
async def test_transcribe_sends_the_language_where_ai_service_reads_it():
    """The route declares `language` as a query parameter; as form data it was ignored."""
    from app.clients.ai_service_client import AIServiceClient

    response = MagicMock()
    response.json.return_value = {"text": "hi"}
    http = AsyncMock()
    http.post = AsyncMock(return_value=response)

    await AIServiceClient(base_url="http://ai.test/api/v1", client=http).transcribe_audio(
        audio_bytes=b"x", filename="a.mp3", language="en"
    )

    assert http.post.call_args.kwargs["params"] == {"language": "en"}
    assert "data" not in http.post.call_args.kwargs
