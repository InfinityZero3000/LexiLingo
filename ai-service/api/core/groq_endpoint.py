"""Groq chat-completions URL, overridable for load tests against a local stub."""

from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlparse

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


def _is_internal_host(host: str) -> bool:
    if not host:
        return False
    if host == "localhost" or "." not in host:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


def groq_chat_url() -> str:
    """The Groq key is sent to this URL, so only internal hosts may replace it."""
    override = os.getenv("GROQ_BASE_URL", "").strip().rstrip("/")
    if not override:
        return GROQ_CHAT_URL
    parsed = urlparse(override)
    if parsed.scheme not in {"http", "https"} or not _is_internal_host(parsed.hostname or ""):
        raise ValueError("GROQ_BASE_URL must point at an internal host (service name, localhost or private IP)")
    return f"{override}/chat/completions"
