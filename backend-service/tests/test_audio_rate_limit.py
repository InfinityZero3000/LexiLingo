"""The TTS cap is off by default and, when on, counts per learner."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.services import audio_rate_limit
from app.services.audio_rate_limit import enforce_tts_rate_limit


@pytest.fixture(autouse=True)
def _no_redis():
    audio_rate_limit._memory.clear()
    with patch("app.services.audio_rate_limit.RedisClient.get_instance",
               new=AsyncMock(return_value=None)):
        yield


@pytest.mark.asyncio
async def test_off_by_default_never_refuses(monkeypatch):
    assert settings.TTS_RATE_LIMIT_ENABLED is False
    user = uuid.uuid4()
    for _ in range(500):
        await enforce_tts_rate_limit(user)


@pytest.mark.asyncio
async def test_on_it_refuses_past_the_limit_per_learner(monkeypatch):
    monkeypatch.setattr(settings, "TTS_RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "TTS_RATE_LIMIT_PER_MINUTE", 3)
    user, other = uuid.uuid4(), uuid.uuid4()
    for _ in range(3):
        await enforce_tts_rate_limit(user)
    with pytest.raises(HTTPException) as exc:
        await enforce_tts_rate_limit(user)
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "60"
    await enforce_tts_rate_limit(other)
