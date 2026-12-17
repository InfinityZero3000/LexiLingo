"""Fake Groq chat-completions server for load tests: realistic streaming latency, no quota.

Point ai-service at it with GROQ_BASE_URL=http://fake-groq:9000/openai/v1.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

TTFT_MS_MIN = float(os.getenv("FAKE_GROQ_TTFT_MS_MIN", "300"))
TTFT_MS_MAX = float(os.getenv("FAKE_GROQ_TTFT_MS_MAX", "800"))
TOKENS_PER_SECOND = float(os.getenv("FAKE_GROQ_TOKENS_PER_SECOND", "40"))
REPLY_TOKENS = int(os.getenv("FAKE_GROQ_REPLY_TOKENS", "60"))
RATE_429 = float(os.getenv("FAKE_GROQ_RATE_429", "0"))
RATE_5XX = float(os.getenv("FAKE_GROQ_RATE_5XX", "0"))
JSON_REPLY = os.getenv("FAKE_GROQ_JSON_REPLY", "{}")
WORDS = "Great job practising English with me today Let us try another sentence together and keep going".split()

app = FastAPI(title="fake-groq")


def _reply_words(count: int) -> list[str]:
    return [WORDS[i % len(WORDS)] for i in range(count)]


def _chunk(completion_id: str, model: str, delta: dict, finish: str | None = None) -> str:
    body = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(body)}\n\n"


def _injected_error() -> JSONResponse | None:
    roll = random.random()
    if roll < RATE_429:
        return JSONResponse({"error": {"message": "rate limit (fake)", "type": "rate_limit_exceeded"}}, 429, {"retry-after": "1"})
    if roll < RATE_429 + RATE_5XX:
        return JSONResponse({"error": {"message": "upstream error (fake)"}}, 503)
    return None


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.post("/openai/v1/chat/completions")
@app.post("/chat/completions")
async def chat_completions(request: Request):
    payload = await request.json()
    failure = _injected_error()
    if failure is not None:
        return failure
    model = payload.get("model", "fake-model")
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    await asyncio.sleep(random.uniform(TTFT_MS_MIN, TTFT_MS_MAX) / 1000)

    wants_json = (payload.get("response_format") or {}).get("type") == "json_object"
    text_words = [JSON_REPLY] if wants_json else _reply_words(REPLY_TOKENS)

    if not payload.get("stream"):
        content = text_words[0] if wants_json else " ".join(text_words)
        return {
            "id": completion_id,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 400, "completion_tokens": len(text_words), "total_tokens": 400 + len(text_words)},
        }

    async def events():
        yield _chunk(completion_id, model, {"role": "assistant"})
        gap = 1.0 / TOKENS_PER_SECOND
        for index, word in enumerate(text_words):
            yield _chunk(completion_id, model, {"content": word if index == 0 else f" {word}"})
            await asyncio.sleep(gap)
        yield _chunk(completion_id, model, {}, finish="stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
