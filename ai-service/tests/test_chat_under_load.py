"""What a learner gets when the providers are full: a bounded wait, a clear answer, and their free turn back."""
import asyncio
import threading
import time
from unittest.mock import AsyncMock, create_autospec

import pytest

import api.services.trace_cag.generate as generate
import api.services.trace_cag.llm_client as llm_client
from api.core import gemini_model, groq_key_pool, quota_guard
from api.services import lexi_chat_service as svc
from api.services import lexi_turn_store
from api.services import tts_service


def test_key_limits_come_from_the_env(monkeypatch):
    monkeypatch.setenv("GROQ_KEY_RPM", "300")
    monkeypatch.setenv("GROQ_KEY_TPM", "not a number")
    limiter = groq_key_pool.GroqKeyPool(["k"], object())._limiters[0]
    assert (limiter.rpm_limit, limiter.tpm_limit, limiter.rpd_limit) == (300, 6000, 14400)


@pytest.mark.parametrize("configured,used", [
    ("", gemini_model.DEFAULT_GEMINI_MODEL),
    ("gemini-2.0-flash", gemini_model.DEFAULT_GEMINI_MODEL),
    ("gemini-3.8-flash", "gemini-3.8-flash"),
])
def test_a_retired_gemini_model_is_never_called(monkeypatch, configured, used):
    monkeypatch.setenv("GEMINI_MODEL", configured)
    assert gemini_model.resolve_gemini_model() == used


@pytest.fixture
def no_free_key(monkeypatch):
    acquire = create_autospec(groq_key_pool.try_acquire_groq_key, return_value=None)
    monkeypatch.setattr(groq_key_pool, "try_acquire_groq_key", acquire)
    monkeypatch.setattr(groq_key_pool, "get_configured_key_count", lambda: 3)
    monkeypatch.setattr(generate, "_provider_is_disabled", lambda name: False)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    return acquire


async def _turn() -> tuple[dict, float]:
    info: dict = {}
    started = time.monotonic()
    async for _ in generate.stream_llm_tokens(system_prompt="s", messages=[], user_input="hi", provider_info=info):
        pass
    return info, time.monotonic() - started


@pytest.mark.asyncio
async def test_only_so_many_turns_wait_for_a_key(no_free_key, monkeypatch):
    monkeypatch.setattr(generate, "_GROQ_LEASE_WAIT_SECONDS", 0.5)
    monkeypatch.setattr(generate, "_GROQ_MAX_WAITING", 2)
    turns = await asyncio.gather(*(_turn() for _ in range(6)))
    assert all(info["busy"] for info, _ in turns)
    assert sum(took >= 0.5 for _, took in turns) == 2
    assert generate._groq_waiting == 0


@pytest.mark.asyncio
async def test_a_long_provider_queue_is_given_up(monkeypatch):
    monkeypatch.setitem(llm_client._PROVIDER_NEXT_REQUEST_AT, "gemini", time.monotonic() + 60)
    monkeypatch.setattr(llm_client, "_provider_is_disabled", lambda name: False)
    started = time.monotonic()
    out = await llm_client._throttled_post_json(provider="gemini", url="http://x", payload={}, max_wait=5)
    assert out is None and time.monotonic() - started < 1


class _Counter:
    def __init__(self, **values):
        self.values = values

    async def eval(self, script, _n, key):
        assert script is quota_guard._REFUND
        self.values[key] = max(0, self.values.get(key, 0) - 1)


@pytest.mark.asyncio
async def test_an_apology_gives_the_free_turn_back_and_an_answer_does_not(monkeypatch):
    key = f"ai:quota:rpd:{quota_guard.LLM_FREE_TIER_KEY}:u:1"
    redis = _Counter(**{key: 4})
    monkeypatch.setattr(quota_guard, "get_redis", AsyncMock(return_value=redis))
    assert await svc.settle_unanswered_turn("u", "groq/qwen", 86400.0) == {}
    assert redis.values[key] == 4
    assert await svc.settle_unanswered_turn("u", lexi_turn_store.SAFE_RESPONSE_MODEL, 86400.0) == {"retry_after": 15}
    assert redis.values[key] == 3


class _Voice:
    def __init__(self):
        self.calls, self.gate = 0, threading.Event()

    def synthesize(self, text):
        self.calls += 1
        self.gate.wait(5)
        return text.encode() * 10


@pytest.mark.asyncio
async def test_speech_is_bounded_and_repeats_come_from_memory():
    voice = _Voice()
    queue = tts_service.SpeechQueue(workers=1, waiting=1, timeout=5, cache_bytes=25)
    running = [asyncio.create_task(queue.synthesize(voice, t)) for t in ("a", "b")]
    await asyncio.sleep(0.05)
    with pytest.raises(tts_service.SpeechBusyError):
        await queue.synthesize(voice, "c")
    voice.gate.set()
    assert await asyncio.gather(*running) == [b"a" * 10, b"b" * 10]
    await queue.synthesize(voice, "a")
    assert voice.calls == 2
    await queue.synthesize(voice, "c")  # 30 bytes would be kept: the least recently used ("b") goes
    assert set(queue._cache) == {"a", "c"} and queue._cache_left == 5


@pytest.mark.asyncio
async def test_a_timed_out_voice_keeps_its_slot_until_the_thread_ends():
    voice = _Voice()
    queue = tts_service.SpeechQueue(workers=1, waiting=0, timeout=0.05, cache_bytes=100)
    with pytest.raises(tts_service.SpeechBusyError, match="too long"):
        await queue.synthesize(voice, "a")
    assert queue._active == 1
    voice.gate.set()
    await asyncio.sleep(0.1)
    assert queue._active == 0
