"""Per-user quota guard for AI endpoints."""

from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass

from fastapi import HTTPException, status
from redis.exceptions import RedisError

from api.clients.entitlement_client import is_premium
from api.core.redis_client import get_redis


logger = logging.getLogger(__name__)


@dataclass
class QuotaDecision:
    allowed: bool
    rpm_used: int
    rpd_used: int
    rpm_limit: int
    rpd_limit: int
    tpm_used: int
    tpd_used: int
    tpm_limit: int
    tpd_limit: int
    backend_available: bool


class UserQuotaGuard:
    """Simple Redis-backed request quota per user and endpoint."""

    def __init__(self) -> None:
        self.rpm_limit = int(os.getenv("AI_USER_RPM_LIMIT", "30"))
        self.rpd_limit = int(os.getenv("AI_USER_RPD_LIMIT", "500"))
        self.tpm_limit = int(os.getenv("AI_USER_TPM_LIMIT", "12000"))
        self.tpd_limit = int(os.getenv("AI_USER_TPD_LIMIT", "200000"))

    async def check_and_consume(
        self,
        user_id: str,
        endpoint_key: str,
        token_cost: int = 0,
        fail_closed: bool = False,
        rpd_limit: int | None = None,
    ) -> QuotaDecision:
        normalized_token_cost = max(int(token_cost), 0)
        # Lets a caller apply a tighter daily cap on its own endpoint_key
        # (e.g. a free-tier chat cap) without affecting the shared abuse
        # ceiling every other call to this guard still uses.
        effective_rpd_limit = self.rpd_limit if rpd_limit is None else rpd_limit

        unavailable = QuotaDecision(
            # Default is fail-open for resilience; sensitive endpoints can opt into fail-closed.
            allowed=not fail_closed,
            rpm_used=0,
            rpd_used=0,
            rpm_limit=self.rpm_limit,
            rpd_limit=effective_rpd_limit,
            tpm_used=0,
            tpd_used=0,
            tpm_limit=self.tpm_limit,
            tpd_limit=self.tpd_limit,
            backend_available=False,
        )
        try:
            redis_client = await get_redis()
        except Exception as exc:
            logger.warning("Quota backend unavailable: %s", type(exc).__name__)
            return unavailable
        if redis_client is None:
            return unavailable

        now = int(time.time())
        minute_bucket = now // 60
        day_bucket = now // 86400

        rpm_key = f"ai:quota:rpm:{endpoint_key}:{user_id}:{minute_bucket}"
        rpd_key = f"ai:quota:rpd:{endpoint_key}:{user_id}:{day_bucket}"
        tpm_key = f"ai:quota:tpm:{endpoint_key}:{user_id}:{minute_bucket}"
        tpd_key = f"ai:quota:tpd:{endpoint_key}:{user_id}:{day_bucket}"

        pipeline = redis_client.pipeline()
        pipeline.incr(rpm_key)
        pipeline.expire(rpm_key, 70)
        pipeline.incr(rpd_key)
        pipeline.expire(rpd_key, 86400 + 300)
        pipeline.incrby(tpm_key, normalized_token_cost)
        pipeline.expire(tpm_key, 70)
        pipeline.incrby(tpd_key, normalized_token_cost)
        pipeline.expire(tpd_key, 86400 + 300)
        try:
            result = await pipeline.execute()
        except (RedisError, RuntimeError, OSError) as exc:
            logger.warning("Quota backend failed: %s", type(exc).__name__)
            return unavailable

        rpm_used = int(result[0])
        rpd_used = int(result[2])
        tpm_used = int(result[4])
        tpd_used = int(result[6])
        allowed = (
            rpm_used <= self.rpm_limit
            and rpd_used <= effective_rpd_limit
            and tpm_used <= self.tpm_limit
            and tpd_used <= self.tpd_limit
        )

        return QuotaDecision(
            allowed=allowed,
            rpm_used=rpm_used,
            rpd_used=rpd_used,
            rpm_limit=self.rpm_limit,
            rpd_limit=effective_rpd_limit,
            tpm_used=tpm_used,
            tpd_used=tpd_used,
            tpm_limit=self.tpm_limit,
            tpd_limit=self.tpd_limit,
            backend_available=True,
        )


    async def peek_daily_used(self, user_id: str, endpoint_key: str) -> int | None:
        """Today's request count for endpoint_key without consuming one; None when
        the backend is unavailable."""
        try:
            redis_client = await get_redis()
        except Exception as exc:
            logger.warning("Quota backend unavailable: %s", type(exc).__name__)
            return None
        if redis_client is None:
            return None
        day_bucket = int(time.time()) // 86400
        try:
            raw = await redis_client.get(f"ai:quota:rpd:{endpoint_key}:{user_id}:{day_bucket}")
        except (RedisError, RuntimeError, OSError) as exc:
            logger.warning("Quota backend failed: %s", type(exc).__name__)
            return None
        return int(raw or 0)


_guard = UserQuotaGuard()

_REFUND = """
if tonumber(redis.call('GET', KEYS[1]) or '0') > 0 then return redis.call('DECR', KEYS[1]) end
return 0
"""


async def refund_daily_request(user_id: str, endpoint_key: str, charged_at: float) -> None:
    """Give back one request of the day it was charged on; a user who was never charged is untouched."""
    key = f"ai:quota:rpd:{endpoint_key}:{user_id}:{int(charged_at) // 86400}"
    try:
        await (await get_redis()).eval(_REFUND, 1, key)
    except Exception as exc:
        logger.warning("Quota refund failed: %s", type(exc).__name__)


def estimate_text_tokens(text: str) -> int:
    """Rough text token estimate for quota accounting."""
    normalized = (text or "").strip()
    if not normalized:
        return 1
    return max(1, math.ceil(len(normalized) / 4))


def default_token_cost_for_endpoint(endpoint_key: str, text: str | None = None) -> int:
    """Get endpoint-aware token reservation for per-user AI quotas."""
    base_defaults = {
        "lexi.chat": int(os.getenv("AI_TOKEN_COST_LEXI_CHAT", "1200")),
        "topic.start_session": int(os.getenv("AI_TOKEN_COST_TOPIC_START", "400")),
        "topic.send_message": int(os.getenv("AI_TOKEN_COST_TOPIC_SEND", "1000")),
        "stt.transcribe": int(os.getenv("AI_TOKEN_COST_STT", "500")),
        "tts.synthesize": int(os.getenv("AI_TOKEN_COST_TTS", "64")),
        "voice.turn": int(os.getenv("AI_TOKEN_COST_VOICE_TURN", "160")),
    }
    base = base_defaults.get(endpoint_key, int(os.getenv("AI_TOKEN_COST_DEFAULT", "300")))
    if text is None:
        return max(base, 1)
    return max(base, estimate_text_tokens(text))


async def enforce_user_quota(
    user_id: str,
    endpoint_key: str,
    *,
    token_cost: int = 0,
    fail_closed: bool = False,
    rpd_limit: int | None = None,
) -> QuotaDecision:
    decision = await _guard.check_and_consume(
        user_id=user_id,
        endpoint_key=endpoint_key,
        token_cost=token_cost,
        fail_closed=fail_closed,
        rpd_limit=rpd_limit,
    )
    if not decision.backend_available and fail_closed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "AI quota backend unavailable",
                "endpoint": endpoint_key,
            },
        )

    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "AI request quota exceeded",
                "endpoint": endpoint_key,
                "rpm_used": decision.rpm_used,
                "rpm_limit": decision.rpm_limit,
                "rpd_used": decision.rpd_used,
                "rpd_limit": decision.rpd_limit,
                "tpm_used": decision.tpm_used,
                "tpm_limit": decision.tpm_limit,
                "tpd_used": decision.tpd_used,
                "tpd_limit": decision.tpd_limit,
            },
        )
    return decision


# Premium's pitch is "unlimited AI chat", so the Free cap is one daily budget
# shared by every user-facing LLM chat endpoint. Per-endpoint keys let a free
# learner move to another chat surface once Lexi said no.
LLM_FREE_TIER_KEY = "llm.free_tier"
LLM_FREE_DAILY_LIMIT = int(
    os.getenv("LLM_FREE_DAILY_LIMIT", os.getenv("LEXI_CHAT_FREE_DAILY_LIMIT", "30"))
)
# Reply chips and visual cards decorate a message already sent, so they do not
# take a Free turn; this smaller daily limit keeps them from being a free LLM proxy.
LLM_FREE_AUX_DAILY_LIMIT = int(os.getenv("LLM_FREE_AUX_DAILY_LIMIT", "60"))


def seconds_until_quota_reset(now: float | None = None) -> int:
    """Daily counters are UTC-day buckets, so they reset at the next UTC midnight."""
    current = int(time.time() if now is None else now)
    return 86400 - current % 86400


def _free_limit_reached() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "message": "Free daily AI chat limit reached",
            "reason": "free_daily_limit",
            "endpoint": LLM_FREE_TIER_KEY,
            "rpd_limit": LLM_FREE_DAILY_LIMIT,
            "retry_after": seconds_until_quota_reset(),
        },
    )


async def _enforce_free_tier_cap(user_id: str) -> None:
    if await is_premium(user_id):
        return
    try:
        await enforce_user_quota(
            user_id,
            LLM_FREE_TIER_KEY,
            fail_closed=True,
            rpd_limit=LLM_FREE_DAILY_LIMIT,
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise _free_limit_reached() from exc


async def enforce_llm_quota(user_id: str, endpoint_key: str, *, text: str = "") -> QuotaDecision:
    """The one quota check before a user-facing LLM call. The endpoint's abuse
    ceiling first, then the shared Free cap, so a ceiling refusal never spends a
    Free turn and a Free-cap refusal keeps its own reason."""
    decision = await enforce_user_quota(
        user_id,
        endpoint_key,
        token_cost=default_token_cost_for_endpoint(endpoint_key, text=text),
        fail_closed=True,
    )
    await _enforce_free_tier_cap(user_id)
    return decision


async def ensure_free_cap_available(user_id: str) -> None:
    """Refuse a free learner with no Free turn left, without spending one (a
    voice ticket: the turns are charged, a reconnect must not be)."""
    if await is_premium(user_id):
        return
    used = await _guard.peek_daily_used(user_id, LLM_FREE_TIER_KEY)
    if used is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"message": "AI quota backend unavailable", "endpoint": LLM_FREE_TIER_KEY},
        )
    if used >= LLM_FREE_DAILY_LIMIT:
        raise _free_limit_reached()


async def enforce_llm_aux_quota(user_id: str, endpoint_key: str) -> QuotaDecision:
    """Abuse ceiling for an LLM call that is not a chat turn; free learners get
    LLM_FREE_AUX_DAILY_LIMIT a day on it."""
    rpd_limit = None if await is_premium(user_id) else LLM_FREE_AUX_DAILY_LIMIT
    return await enforce_user_quota(user_id, endpoint_key, rpd_limit=rpd_limit)
