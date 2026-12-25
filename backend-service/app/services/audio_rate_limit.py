"""Per-learner cap on speech synthesised for exercises and games."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from app.core.config import settings
from app.core.window_counter import count_in_window

_WINDOW_SECONDS = 60


async def enforce_tts_rate_limit(user_id: uuid.UUID) -> None:
    """429 once a learner passes TTS_RATE_LIMIT_PER_MINUTE; a no-op while the flag is off."""
    if not settings.TTS_RATE_LIMIT_ENABLED:
        return
    limit = settings.TTS_RATE_LIMIT_PER_MINUTE
    count = await count_in_window(f"rl:tts:{user_id}", _WINDOW_SECONDS)
    if count > limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many audio requests; try again in a minute",
            headers={"Retry-After": str(_WINDOW_SECONDS)},
        )
