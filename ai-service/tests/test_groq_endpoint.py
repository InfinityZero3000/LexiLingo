import pytest

from api.core.groq_endpoint import GROQ_CHAT_URL, groq_chat_url


def test_default_is_the_real_groq_url(monkeypatch):
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    assert groq_chat_url() == GROQ_CHAT_URL == "https://api.groq.com/openai/v1/chat/completions"


def test_blank_override_keeps_the_default(monkeypatch):
    monkeypatch.setenv("GROQ_BASE_URL", "  ")
    assert groq_chat_url() == GROQ_CHAT_URL


@pytest.mark.parametrize(
    "base",
    ["http://fake-groq:9000/openai/v1", "http://localhost:9000/v1/", "http://10.0.0.5:9000/v1", "http://127.0.0.1:9000/v1"],
)
def test_internal_hosts_may_replace_the_url(monkeypatch, base):
    monkeypatch.setenv("GROQ_BASE_URL", base)
    assert groq_chat_url() == base.rstrip("/") + "/chat/completions"


@pytest.mark.parametrize(
    "base",
    ["https://evil.example.com/v1", "http://8.8.8.8/v1", "ftp://fake-groq/v1", "https://api.groq.com.evil.io/v1"],
)
def test_public_or_non_http_hosts_are_refused(monkeypatch, base):
    monkeypatch.setenv("GROQ_BASE_URL", base)
    with pytest.raises(ValueError):
        groq_chat_url()
