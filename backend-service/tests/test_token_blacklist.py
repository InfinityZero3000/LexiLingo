"""A logged-out access token stays refused, however its signature is spelled."""

import hashlib
from unittest.mock import AsyncMock

import pytest

from app.core.redis import RedisClient
from app.core.security import create_access_token
from app.core.token_blacklist import TokenBlacklist

pytestmark = pytest.mark.asyncio
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


class FakeRedis(dict):
    async def setex(self, key, ttl, value):
        self[key] = value

    async def exists(self, *keys):
        return sum(key in self for key in keys)

    async def delete(self, *keys):
        for key in keys:
            self.pop(key, None)


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=fake))
    return fake


async def test_every_spelling_of_a_logged_out_token_is_refused(redis):
    token = create_access_token(data={"sub": "u1"})
    # 32 bytes leave two spare bits in the last character, so four characters decode to the same
    # signature. Some library versions refuse the other three; the blacklist must not rely on it.
    first = ALPHABET.index(token[-1]) // 4 * 4
    spellings = [token[:-1] + c for c in ALPHABET[first : first + 4]]
    assert token in spellings

    await TokenBlacklist.add(token)

    assert [await TokenBlacklist.is_blacklisted(s) for s in spellings] == [True] * len(spellings)
    assert not await TokenBlacklist.is_blacklisted(create_access_token(data={"sub": "u2"}))


async def test_a_token_logged_out_by_the_previous_release_stays_refused(redis):
    token = create_access_token(data={"sub": "u1"})
    redis[f"blacklist:token:{token[-32:]}"] = "u1"

    assert await TokenBlacklist.is_blacklisted(token)


async def test_an_ai_service_on_the_previous_release_still_sees_the_logout(redis):
    token = create_access_token(data={"sub": "u1"})
    await TokenBlacklist.add(token)

    assert f"blacklist:token:{token[-32:]}" in redis
    await TokenBlacklist.remove(token)
    assert not redis


async def test_the_keys_match_ai_service():
    # The same format is asserted in ai-service tests/test_auth_revocation.py.
    assert TokenBlacklist._keys("header.payload." + "s" * 43) == (
        "blacklist:token:" + hashlib.sha256(b"header.payload").hexdigest(),
        "blacklist:token:" + "s" * 32,
    )
