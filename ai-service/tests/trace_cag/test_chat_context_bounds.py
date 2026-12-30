"""What a chat turn sends out: a history no larger than one key accepts, and nothing of the learner's to a web search."""

import asyncio
from unittest.mock import AsyncMock, create_autospec

import pytest

from api.core import groq_key_pool
from api.core.rate_limiter import RedisRateLimiter
from api.services import document_intelligence as di
from api.services.trace_cag import generate as gen
from api.services.trace_cag import retrieve
from api.services.trace_cag.llm_client import estimate_chat_tokens
from api.services.trace_cag.state import create_initial_state

LONGEST = 4000


def _prompt(history, user_input="Thanks!", **state):
    return gen.build_generation_prompt({
        "user_input": user_input, "learner_profile": {"level": "B1"}, "conversation_history": history, **state,
    })[1]


def _admitted(messages) -> bool:
    limiter = RedisRateLimiter(None, "k", rpm_limit=30, tpm_limit=groq_key_pool._GROQ_FREE_TPM, rpd_limit=1000)
    return limiter.blocked_by(0, 0, 0, estimate_chat_tokens(messages, 512)) is None


@pytest.mark.parametrize("extra", [
    {},
    {"retrieved_context": "r" * 6000},
    {"external_context": [{"text": "w" * 1200, "source": "s"}] * 6},
])
def test_twelve_of_the_longest_messages_still_fit_an_idle_key(monkeypatch, extra):
    monkeypatch.delenv("GROQ_KEY_TPM", raising=False)
    history = [{"role": role, "content": f"{n}" + "x" * LONGEST} for n in range(6) for role in ("user", "assistant")]
    messages = _prompt(history, "y" * LONGEST, **extra)
    assert messages[-1] == {"role": "user", "content": "y" * LONGEST}
    assert _admitted(messages)


def test_the_newest_messages_are_the_ones_kept():
    history = [{"role": "user", "content": f"{n} " + "x" * 3000} for n in range(12)]
    kept = [m["content"].split()[0] for m in _prompt(history) if m["role"] == "user"][:-1]
    assert kept == ["10", "11"]


def test_an_ordinary_conversation_is_sent_whole():
    history = [{"role": role, "content": "A short line about my weekend. " * 4}
               for _ in range(6) for role in ("user", "assistant")]
    assert _prompt(history)[1:-1] == history


def test_the_cached_history_format_is_bounded_too():
    history = [{"user": "u" * LONGEST, "ai": "a" * LONGEST}] * 12
    assert _admitted(_prompt(history))


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [
    "Today I have a doctor appointment about my pregnancy.",
    "Yesterday I went to the market with my sister.",
    "Do you know how to say this politely?",
    "Hôm qua tôi đi học muộn.",
    "I like my current job.",
])
async def test_a_learners_message_never_reaches_a_web_search(monkeypatch, message):
    docs = create_autospec(di.DocumentIntelligenceService, instance=True)
    docs.query_local.return_value = [{"content": "local note", "score": 0.9, "id": "c1", "source": "notes.md"}]
    monkeypatch.setattr(retrieve, "get_doc_intel_service", lambda: docs)
    monkeypatch.setattr(retrieve.settings, "KG_ENABLED", False)
    monkeypatch.setattr(retrieve.settings, "LEARNER_STATE_MODE", "off")
    out = await retrieve.retrieve_node(create_initial_state(user_input=message, session_id="s1"))
    docs.query_l2.assert_not_awaited()
    docs.query_local.assert_awaited_once_with(message)
    assert out["external_context"] == [{"text": "local note", "source": "notes.md"}]


def test_a_local_lookup_does_not_search_the_web_on_a_miss():
    service = di.DocumentIntelligenceService.__new__(di.DocumentIntelligenceService)
    service.knowledge_index, service._by_id, service._warned_dim = [], {}, False
    service.embedder = type("E", (), {"embed_text": staticmethod(lambda _text: di.np.ones(4))})()
    service._search_tavily = AsyncMock(return_value=[])
    assert asyncio.run(service.query_local("Hanoi weather today")) == []
    service._search_tavily.assert_not_awaited()
