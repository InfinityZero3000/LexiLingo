"""Short circuit for a rejected YouTube credential, shared by workers/API."""

import hashlib

import httpx
from fastapi import HTTPException

from app.core.cache import get_cached, set_cached
from app.core.config import settings


def _cooldown_key(key: str) -> str:
    return "youtube:credential-rejected:" + hashlib.sha256(key.encode()).hexdigest()[:16]


def key_rejected(response: httpx.Response) -> bool:
    return response.status_code in (400, 403) and (
        "API_KEY_INVALID" in response.text or "API key not valid" in response.text
    )


async def remember_rejection(response: httpx.Response) -> None:
    key = settings.YOUTUBE_API_KEY
    if key and key_rejected(response):
        await set_cached(_cooldown_key(key), True, ttl=300)


async def ensure_available() -> None:
    """Fresh cache reads bypass this check; only real upstream calls are gated."""
    key = settings.YOUTUBE_API_KEY
    if not key or await get_cached(_cooldown_key(key)):
        raise HTTPException(503, "YouTube service temporarily unavailable.")
