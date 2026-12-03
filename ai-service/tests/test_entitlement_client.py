"""is_premium must fail OPEN to "free tier" on any error — a missed
entitlement check costs one chat message's cap, never blocks the chat."""

import httpx
import pytest

from api.clients import entitlement_client
from api.core.redis_client import RedisClient


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeAsyncClient:
    def __init__(self, response=None, error: Exception | None = None):
        self._response = response
        self._error = error
        self.calls = 0

    async def get(self, *args, **kwargs):
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._response


class _FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttls[key] = ex


@pytest.fixture(autouse=True)
def _reset_client(monkeypatch):
    # is_premium reuses one pooled client across calls — reset it so each
    # test's fake client is the one actually hit, not a previous test's.
    monkeypatch.setattr(entitlement_client, "_client", None)


class _Redis:
    """Stands in for RedisClient.get_instance: down by default, a _FakeRedis when `up`."""

    def __init__(self):
        self.up: _FakeRedis | None = None
        self.calls = 0
        self.hang = False

    async def get_instance(self):
        self.calls += 1
        if self.hang:
            import asyncio

            await asyncio.sleep(30)
        if self.up is None:
            raise RuntimeError("Redis is down")
        return self.up


@pytest.fixture(autouse=True)
def redis_down(monkeypatch):
    stand_in = _Redis()
    monkeypatch.setattr(RedisClient, "get_instance", stand_in.get_instance)
    return stand_in


@pytest.fixture
def redis_up(redis_down):
    redis_down.up = _FakeRedis()
    return redis_down.up


def _backend(monkeypatch, client):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "secret")
    monkeypatch.setattr(entitlement_client, "_get_client", lambda: client)


@pytest.mark.asyncio
async def test_is_premium_true_on_active_entitlement(monkeypatch):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "secret")
    monkeypatch.setattr(
        entitlement_client,
        "_get_client",
        lambda: _FakeAsyncClient(response=_FakeResponse(200, {"active": True})),
    )

    assert await entitlement_client.is_premium("user-1") is True


@pytest.mark.asyncio
async def test_is_premium_false_when_not_active(monkeypatch):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "secret")
    monkeypatch.setattr(
        entitlement_client,
        "_get_client",
        lambda: _FakeAsyncClient(response=_FakeResponse(200, {"active": False})),
    )

    assert await entitlement_client.is_premium("user-1") is False


@pytest.mark.asyncio
async def test_is_premium_fails_open_on_transport_error(monkeypatch):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "secret")
    monkeypatch.setattr(
        entitlement_client,
        "_get_client",
        lambda: _FakeAsyncClient(error=httpx.ConnectTimeout("boom")),
    )

    assert await entitlement_client.is_premium("user-1") is False


@pytest.mark.asyncio
async def test_is_premium_fails_open_on_http_error_status(monkeypatch):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "secret")
    monkeypatch.setattr(
        entitlement_client,
        "_get_client",
        lambda: _FakeAsyncClient(response=_FakeResponse(401, {})),
    )

    assert await entitlement_client.is_premium("user-1") is False


@pytest.mark.asyncio
async def test_is_premium_false_when_no_internal_token_configured(monkeypatch):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "")

    assert await entitlement_client.is_premium("user-1") is False


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [True, False])
async def test_a_definite_answer_is_asked_of_backend_once_and_kept_for_a_minute(monkeypatch, redis_up, active):
    client = _FakeAsyncClient(response=_FakeResponse(200, {"active": active}))
    _backend(monkeypatch, client)

    assert await entitlement_client.is_premium("user-1") is active
    assert await entitlement_client.is_premium("user-1") is active
    assert await entitlement_client.is_premium("user-1") is active

    assert client.calls == 1
    assert redis_up.ttls == {"entitlement:premium:user-1": 60}


@pytest.mark.asyncio
async def test_each_user_and_entitlement_has_its_own_entry(monkeypatch, redis_up):
    client = _FakeAsyncClient(response=_FakeResponse(200, {"active": True}))
    _backend(monkeypatch, client)

    await entitlement_client.is_premium("user-1")
    await entitlement_client.is_premium("user-2")
    await entitlement_client.is_premium("user-1", entitlement_id="ad_free")

    assert client.calls == 3
    assert set(redis_up.data) == {
        "entitlement:premium:user-1", "entitlement:premium:user-2", "entitlement:ad_free:user-1",
    }


@pytest.mark.asyncio
async def test_with_redis_down_every_call_still_reaches_backend(monkeypatch):
    client = _FakeAsyncClient(response=_FakeResponse(200, {"active": True}))
    _backend(monkeypatch, client)

    assert await entitlement_client.is_premium("user-1") is True
    assert await entitlement_client.is_premium("user-1") is True

    assert client.calls == 2


@pytest.mark.asyncio
async def test_a_redis_that_hangs_costs_half_a_second_not_the_request(monkeypatch, redis_down):
    redis_down.hang = True
    monkeypatch.setattr(entitlement_client, "_CACHE_TIMEOUT_SECONDS", 0.05)
    client = _FakeAsyncClient(response=_FakeResponse(200, {"active": True}))
    _backend(monkeypatch, client)

    assert await entitlement_client.is_premium("user-1") is True
    assert client.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "client",
    [
        _FakeAsyncClient(error=httpx.ConnectTimeout("boom")),
        _FakeAsyncClient(response=_FakeResponse(500, {})),
        _FakeAsyncClient(response=_FakeResponse(401, {})),
    ],
    ids=["timeout", "500", "401"],
)
async def test_an_error_is_never_remembered_so_the_next_turn_asks_again(monkeypatch, redis_up, client):
    _backend(monkeypatch, client)

    assert await entitlement_client.is_premium("user-1") is False
    assert await entitlement_client.is_premium("user-1") is False

    assert client.calls == 2
    assert redis_up.data == {}


@pytest.mark.asyncio
async def test_a_value_redis_holds_that_is_not_ours_is_ignored(monkeypatch, redis_up):
    redis_up.data["entitlement:premium:user-1"] = "garbage"
    client = _FakeAsyncClient(response=_FakeResponse(200, {"active": True}))
    _backend(monkeypatch, client)

    assert await entitlement_client.is_premium("user-1") is True
    assert client.calls == 1
    assert redis_up.data["entitlement:premium:user-1"] == "1"


@pytest.mark.asyncio
async def test_no_token_means_free_tier_without_touching_redis_or_backend(monkeypatch, redis_down):
    monkeypatch.setattr(entitlement_client.settings, "LEARNER_STATE_INTERNAL_TOKEN", "")

    assert await entitlement_client.is_premium("user-1") is False
    assert redis_down.calls == 0
