from unittest.mock import patch

import pytest
from fastapi import HTTPException

from api.core import quota_guard


class _FakePipeline:
    def __init__(self, redis_client):
        self.redis_client = redis_client
        self.ops = []

    def incr(self, key):
        self.ops.append(("incr", key))
        return self

    def incrby(self, key, amount):
        self.ops.append(("incrby", key, int(amount)))
        return self

    def expire(self, key, _ttl):
        self.ops.append(("expire", key))
        return self

    async def execute(self):
        out = []
        for entry in self.ops:
            op = entry[0]
            key = entry[1]
            if op == "incr":
                self.redis_client.counters[key] = self.redis_client.counters.get(key, 0) + 1
                out.append(self.redis_client.counters[key])
            elif op == "incrby":
                amount = entry[2]
                self.redis_client.counters[key] = self.redis_client.counters.get(key, 0) + amount
                out.append(self.redis_client.counters[key])
            else:
                out.append(True)
        self.ops.clear()
        return out


class _FakeRedis:
    def __init__(self):
        self.counters = {}

    async def get(self, key):
        return self.counters.get(key)

    def pipeline(self):
        return _FakePipeline(self)


@pytest.mark.asyncio
async def test_enforce_user_quota_allows_under_limit(monkeypatch):
    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)

    guard = quota_guard.UserQuotaGuard()
    guard.rpm_limit = 5
    guard.rpd_limit = 10
    monkeypatch.setattr(quota_guard, "_guard", guard)

    decision = await quota_guard.enforce_user_quota("u1", "lexi.chat")

    assert decision.allowed is True
    assert decision.rpm_used == 1
    assert decision.rpd_used == 1
    assert decision.tpm_used == 0
    assert decision.tpd_used == 0


@pytest.mark.asyncio
async def test_enforce_user_quota_blocks_over_limit(monkeypatch):
    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)

    guard = quota_guard.UserQuotaGuard()
    guard.rpm_limit = 1
    guard.rpd_limit = 100
    monkeypatch.setattr(quota_guard, "_guard", guard)

    await quota_guard.enforce_user_quota("u2", "stt.transcribe")

    with pytest.raises(HTTPException) as exc:
        await quota_guard.enforce_user_quota("u2", "stt.transcribe")

    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_enforce_user_quota_blocks_over_token_limit(monkeypatch):
    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)

    guard = quota_guard.UserQuotaGuard()
    guard.rpm_limit = 100
    guard.rpd_limit = 1000
    guard.tpm_limit = 100
    guard.tpd_limit = 1000
    monkeypatch.setattr(quota_guard, "_guard", guard)

    await quota_guard.enforce_user_quota("u3", "lexi.chat", token_cost=80)

    with pytest.raises(HTTPException) as exc:
        await quota_guard.enforce_user_quota("u3", "lexi.chat", token_cost=30)

    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_enforce_user_quota_rpd_limit_override(monkeypatch):
    """The Free cap passes a tighter rpd_limit than the guard's own abuse
    ceiling, on its own endpoint_key."""
    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)

    guard = quota_guard.UserQuotaGuard()
    guard.rpm_limit = 100
    guard.rpd_limit = 1000  # the shared abuse ceiling — must not apply here
    monkeypatch.setattr(quota_guard, "_guard", guard)

    first = await quota_guard.enforce_user_quota(
        "u5", "llm.free_tier", rpd_limit=2
    )
    assert first.allowed is True
    assert first.rpd_limit == 2

    second = await quota_guard.enforce_user_quota(
        "u5", "llm.free_tier", rpd_limit=2
    )
    assert second.allowed is True

    with pytest.raises(HTTPException) as exc:
        await quota_guard.enforce_user_quota("u5", "llm.free_tier", rpd_limit=2)
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_enforce_user_quota_fail_closed_when_redis_unavailable(monkeypatch):
    async def _fake_get_redis():
        return None

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)

    guard = quota_guard.UserQuotaGuard()
    monkeypatch.setattr(quota_guard, "_guard", guard)

    with pytest.raises(HTTPException) as exc:
        await quota_guard.enforce_user_quota("u4", "lexi.chat", fail_closed=True)

    assert exc.value.status_code == 503


def _install_fake_redis(monkeypatch, *, rpd_limit=500, free_limit=30):
    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr(quota_guard, "get_redis", _fake_get_redis)
    guard = quota_guard.UserQuotaGuard()
    guard.rpm_limit = 1000
    guard.rpd_limit = rpd_limit
    guard.tpm_limit = 10_000_000
    guard.tpd_limit = 10_000_000
    monkeypatch.setattr(quota_guard, "_guard", guard)
    monkeypatch.setattr(quota_guard, "LLM_FREE_DAILY_LIMIT", free_limit)
    return fake_redis


async def _not_premium(user_id: str, *, entitlement_id: str = "premium") -> bool:
    return False


async def _premium(user_id: str, *, entitlement_id: str = "premium") -> bool:
    return True


@pytest.mark.asyncio
async def test_free_cap_is_shared_across_chat_endpoints(monkeypatch):
    """20 Lexi turns + 10 legacy chat turns use the whole Free day; the 31st
    is refused whichever surface it comes from."""
    _install_fake_redis(monkeypatch)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_not_premium):
        for _ in range(20):
            await quota_guard.enforce_llm_quota("free1", "lexi.chat", text="hi")
        for _ in range(10):
            await quota_guard.enforce_llm_quota("free1", "chat.messages", text="hi")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_quota("free1", "chat.messages", text="hi")
        with pytest.raises(HTTPException) as topic_exc:
            await quota_guard.enforce_llm_quota("free1", "topic.send_message", text="hi")

    assert exc.value.status_code == 429
    assert exc.value.detail["reason"] == "free_daily_limit"
    assert topic_exc.value.status_code == 429


@pytest.mark.asyncio
async def test_premium_is_not_charged_the_free_cap(monkeypatch):
    fake_redis = _install_fake_redis(monkeypatch, free_limit=2)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_premium):
        for _ in range(10):
            await quota_guard.enforce_llm_quota("prem1", "chat.messages", text="hi")

    assert not any("llm.free_tier" in key for key in fake_redis.counters)


@pytest.mark.asyncio
async def test_abuse_ceiling_still_applies_per_endpoint_for_premium(monkeypatch):
    _install_fake_redis(monkeypatch, rpd_limit=2)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_premium):
        await quota_guard.enforce_llm_quota("prem2", "lexi.chat")
        await quota_guard.enforce_llm_quota("prem2", "lexi.chat")
        await quota_guard.enforce_llm_quota("prem2", "chat.messages")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_quota("prem2", "lexi.chat")

    assert exc.value.status_code == 429
    assert exc.value.detail["endpoint"] == "lexi.chat"


@pytest.mark.asyncio
async def test_llm_quota_fails_closed_without_redis(monkeypatch):
    async def _no_redis():
        return None

    monkeypatch.setattr(quota_guard, "get_redis", _no_redis)
    monkeypatch.setattr(quota_guard, "_guard", quota_guard.UserQuotaGuard())
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_premium):
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_quota("u9", "topic.send_message", text="hi")

    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_a_ceiling_refusal_spends_no_free_turn(monkeypatch):
    fake_redis = _install_fake_redis(monkeypatch, rpd_limit=1)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_not_premium):
        await quota_guard.enforce_llm_quota("free2", "lexi.chat")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_quota("free2", "lexi.chat")

    assert exc.value.detail["endpoint"] == "lexi.chat"
    free = [v for k, v in fake_redis.counters.items() if k.startswith("ai:quota:rpd:llm.free_tier")]
    assert free == [1]


@pytest.mark.asyncio
async def test_the_free_cap_refusal_says_when_it_resets(monkeypatch):
    _install_fake_redis(monkeypatch, free_limit=1)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_not_premium):
        await quota_guard.enforce_llm_quota("free3", "lexi.chat")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_quota("free3", "voice.turn")

    assert exc.value.detail["reason"] == "free_daily_limit"
    assert 0 < exc.value.detail["retry_after"] <= 86400


def test_seconds_until_quota_reset_counts_to_utc_midnight():
    assert quota_guard.seconds_until_quota_reset(86400 * 10 + 3600) == 86400 - 3600


@pytest.mark.asyncio
async def test_ensure_free_cap_available_checks_without_spending(monkeypatch):
    fake_redis = _install_fake_redis(monkeypatch, free_limit=2)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_not_premium):
        for _ in range(3):
            await quota_guard.ensure_free_cap_available("free4")
        assert fake_redis.counters == {}
        await quota_guard.enforce_llm_quota("free4", "voice.turn")
        await quota_guard.enforce_llm_quota("free4", "voice.turn")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.ensure_free_cap_available("free4")

    assert exc.value.status_code == 429
    assert exc.value.detail["reason"] == "free_daily_limit"


@pytest.mark.asyncio
async def test_aux_llm_calls_have_a_small_free_limit_and_none_for_premium(monkeypatch):
    _install_fake_redis(monkeypatch)
    monkeypatch.setattr(quota_guard, "LLM_FREE_AUX_DAILY_LIMIT", 2)
    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_not_premium):
        await quota_guard.enforce_llm_aux_quota("free5", "lexi.visualize")
        await quota_guard.enforce_llm_aux_quota("free5", "lexi.visualize")
        with pytest.raises(HTTPException) as exc:
            await quota_guard.enforce_llm_aux_quota("free5", "lexi.visualize")
    assert exc.value.status_code == 429

    with patch.object(quota_guard, "is_premium", autospec=True, side_effect=_premium):
        for _ in range(5):
            await quota_guard.enforce_llm_aux_quota("prem5", "lexi.visualize")
