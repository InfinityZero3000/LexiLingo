"""
Middleware for Rate Limiting, Error Handling, and Request Logging
Phase 1 & 5: System Reliability & Security
"""

import hashlib
import re
import time
import math
import logging
from typing import Callable, Dict, List
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import Request, Response, status
from redis.exceptions import NoScriptError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.schemas.common import ErrorResponse, ErrorDetail, ErrorCodes
from app.core.logging_config import set_request_id
from app.services.ops_errors import record_request_error

logger = logging.getLogger(__name__)


# ── Sensitive endpoints that get stricter per-route limits ──
# Scale with global limit: production tight values / development relaxed for load testing
def _build_strict_limits(is_dev: bool) -> Dict[str, int]:
    if is_dev:
        return {
            "/api/v1/auth/login": 300,          # relaxed — load testing from single IP
            "/api/v1/auth/register": 100,
            "/api/v1/auth/forgot-password": 50,
            "/api/v1/auth/verify-email": 100,
            "/api/v1/auth/resend-verification": 50,
            "/api/v1/auth/resend-verification/me": 50,
            "/api/v1/auth/change-unverified-email": 50,
            "/api/v1/auth/admin/login": 100,
            "/api/v1/auth/admin/request-otp": 50,
            "/api/v1/auth/admin/verify-otp": 100,
            "/api/v1/auth/apple": 100,
            "/api/v1/proficiency/record-exercises": 120,
            "/api/v1/news/full-content": 300,
            "/api/v1/youtube/search": 300,
            "/api/v1/podcasts/search": 300,
            "/api/v1/youtube/translate": 300,
        }
    return {
        "/api/v1/auth/login": 10,           # 10 req/min — brute-force protection
        "/api/v1/auth/register": 5,         # 5 req/min — signup abuse
        "/api/v1/auth/verify-email": 10,    # it can check a password
        "/api/v1/auth/forgot-password": 3,  # 3 req/min — email bombing
        "/api/v1/auth/resend-verification": 3,  # 3 req/min — email bombing
        "/api/v1/auth/resend-verification/me": 3,
        "/api/v1/auth/change-unverified-email": 3,
        "/api/v1/auth/admin/login": 5,
        "/api/v1/auth/admin/request-otp": 3,
        "/api/v1/auth/admin/verify-otp": 5,
        # Sign in with Apple; an unknown key id may refetch Apple's keys.
        "/api/v1/auth/apple": 20,
        # Client-graded quiz results. A news quiz posts one batch and a book
        # quiz one result per answer, so a real learner stays far under this.
        "/api/v1/proficiency/record-exercises": 20,
        # Anonymous, and each call fetches third-party content on demand (a
        # scraped page, 100 YouTube quota units, a PodcastIndex query). The app
        # sends no token to them, so they cannot require login; per-IP it is.
        "/api/v1/news/full-content": 30,
        "/api/v1/youtube/search": 20,
        "/api/v1/podcasts/search": 20,
        # Tapping words in captions and articles; new words also spend LLM quota
        # (TRANSLATE_LOOKUPS_*).
        "/api/v1/youtube/translate": 60,
    }

try:
    from app.core.config import settings as _settings
    _STRICT_RATE_LIMITS: Dict[str, int] = _build_strict_limits(_settings.is_development)
except Exception:
    _STRICT_RATE_LIMITS = _build_strict_limits(False)


# ── Sensitive routes: fail CLOSED (503) instead of falling back to
# per-process memory counting when the distributed (Redis) limiter is
# unavailable. A per-process fallback across N worker replicas means an
# attacker can get up to N× the intended limit during a Redis outage —
# acceptable for ordinary traffic, not for brute-force-able auth/reward
# endpoints. (method, path) exact matches, plus prefix matches for
# path-parameterized/wildcard routes.
_SENSITIVE_ROUTES_EXACT = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/verify-email"),
    ("POST", "/api/v1/auth/resend-verification"),
    ("POST", "/api/v1/auth/resend-verification/me"),
    ("POST", "/api/v1/auth/change-unverified-email"),
    ("POST", "/api/v1/auth/admin/login"),
    ("POST", "/api/v1/auth/admin/request-otp"),
    ("POST", "/api/v1/auth/admin/verify-otp"),
    ("POST", "/api/v1/xp/award"),
    ("POST", "/api/v1/challenges/daily/bonus/claim"),
}
# Deliberately NOT sensitive: /api/v1/proficiency/record-exercises. It keeps a
# strict per-minute limit above, but must not fail closed — abusing it only
# inflates the caller's own CEFR score, it grants no XP, and failing closed
# would stop every learner submitting a news or book quiz during a Redis
# outage. The economic half of that flow is POST /xp/award, which is listed.
_SENSITIVE_ROUTE_PREFIXES = (
    ("POST", "/api/v1/challenges/daily/"),  # /{challenge_id}/claim
    ("GET", "/api/v1/integrations/"),
)


def _is_sensitive_route(method: str, path: str) -> bool:
    if (method, path) in _SENSITIVE_ROUTES_EXACT:
        return True
    return any(
        method == prefix_method and path.startswith(prefix)
        for prefix_method, prefix in _SENSITIVE_ROUTE_PREFIXES
    )


class _RedisUnavailable(Exception):
    """Raised internally to distinguish a real Redis failure from a normal
    rate-limit rejection — never silently treated as 'allowed'."""


_COUNT_SCRIPT = """
local function hit(key, window)
  local n = redis.call('INCR', key)
  if n == 1 or redis.call('TTL', key) == -1 then redis.call('EXPIRE', key, window) end
  return n
end
local m = hit(KEYS[1], 60)
local h = hit(KEYS[2], 3600)
local s = 0
if KEYS[3] and m <= tonumber(ARGV[1]) and h <= tonumber(ARGV[2]) then s = hit(KEYS[3], 60) end
return {m, h, s}
"""
# EVAL ships and hashes the script on every request (prod: 457k calls, avg 80 us, 11-15 ms slowlog
# entries). EVALSHA sends 40 bytes; the server only needs the body after a restart or SCRIPT FLUSH.
_COUNT_SCRIPT_SHA = hashlib.sha1(_COUNT_SCRIPT.encode()).hexdigest()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Distributed rate limiting middleware.

    Uses Redis (via RedisClient singleton) for distributed counters when
    available, falling back to in-memory counters so rate limiting still
    works during Redis outages or local development without Redis.

    Two tiers:
      * Global: requests_per_minute / requests_per_hour (all endpoints)
      * Strict: per-path override for sensitive endpoints (login, register…)
    """

    # Set to True in tests via monkeypatch.setattr(RateLimitMiddleware, "_testing", True)
    # This is read at dispatch time (not captured by BaseHTTPMiddleware), so monkeypatch works.
    _testing: bool = False

    def __init__(
        self,
        app,
        requests_per_minute: int = 60,
        requests_per_hour: int = 1000,
    ):
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        self.requests_per_hour = requests_per_hour

        # In-memory fallback storage (used only when Redis is unavailable)
        self._mem_minute: Dict[str, List[datetime]] = defaultdict(list)
        self._mem_hour: Dict[str, List[datetime]] = defaultdict(list)

    # ── helpers ──────────────────────────────────────────────

    @staticmethod
    def _allowlist() -> set[str]:
        from app.core.config import settings
        return {ip.strip() for ip in settings.RATE_LIMIT_ALLOWLIST.split(",") if ip.strip()}

    @staticmethod
    def _client_ip(request: Request) -> str:
        # Only trust X-Forwarded-For when the direct peer is a configured trusted proxy.
        # Accepting the header unconditionally lets any client spoof their IP and
        # bypass all rate limiting.
        from app.core.config import settings
        peer_ip = request.client.host if request.client else None
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded and peer_ip:
            trusted = {ip.strip() for ip in settings.TRUSTED_PROXIES.split(",") if ip.strip()}
            if trusted and peer_ip in trusted:
                return forwarded.split(",")[0].strip()
        return peer_ip or "unknown"

    @staticmethod
    def _limit_key(request: Request, client_ip: str) -> str:
        """Verified learner id when the bearer token is ours, else the client IP.

        Many learners share one IP (school, office, carrier NAT), so a per-IP budget
        throttled all of them at once. The signature is verified here, never trusted
        from the unverified claims, so a forged token falls back to the IP budget.
        """
        header = request.headers.get("authorization", "")
        if header[:7].lower() != "bearer ":
            return client_ip
        from app.core.security import decode_token
        token = header[7:].strip()
        payload = decode_token(token)
        if payload is not None:
            request.state._verified_bearer = (token, payload)
        sub = payload.get("sub") if payload else None
        if not payload or payload.get("type") != "access" or payload.get("purpose") or not isinstance(sub, str) or not sub:
            return client_ip
        return f"u:{sub}"

    # ── Redis-backed counting ────────────────────────────────

    async def _redis_count(
        self,
        redis_client,
        min_key: str,
        hr_key: str,
        strict_key: str | None,
    ) -> tuple[int, int, int]:
        """One Redis round trip: bump the minute and hour counters, and the strict one only while both pass."""
        keys = [min_key, hr_key] + ([strict_key] if strict_key else [])
        try:
            args = (len(keys), *keys, self.requests_per_minute, self.requests_per_hour)
            evalsha = getattr(redis_client, "evalsha", None)
            if evalsha is None:  # minimal clients (the test doubles) speak EVAL only
                result = await redis_client.eval(_COUNT_SCRIPT, *args)
            else:
                try:
                    result = await evalsha(_COUNT_SCRIPT_SHA, *args)
                except NoScriptError:
                    # EVAL runs it and puts it back in the script cache for the next request.
                    result = await redis_client.eval(_COUNT_SCRIPT, *args)
            return int(result[0]), int(result[1]), int(result[2])
        except Exception as exc:
            raise _RedisUnavailable(str(exc)) from exc

    async def _check_redis(self, client_ip: str, path: str, checked_at: float | None = None):
        """
        Check global + strict limits via Redis.
        Returns (allowed, minute_remaining, hour_remaining) or None if Redis
        is unavailable.
        """
        from app.core.redis import RedisClient
        redis_client = await RedisClient.get_instance()
        if redis_client is None:
            return None

        try:
            counter_time = time.time() if checked_at is None else checked_at
            now_minute = int(counter_time // 60)
            now_hour = int(counter_time // 3600)

            min_key = f"rl:min:{client_ip}:{now_minute}"
            hr_key = f"rl:hr:{client_ip}:{now_hour}"
            strict_limit = _STRICT_RATE_LIMITS.get(path)
            strict_key = f"rl:strict:{client_ip}:{path}:{now_minute}" if strict_limit is not None else None

            min_count, hr_count, strict_count = await self._redis_count(
                redis_client, min_key, hr_key, strict_key
            )

            if min_count > self.requests_per_minute:
                return False, 0, max(0, self.requests_per_hour - hr_count)
            if hr_count > self.requests_per_hour:
                return False, max(0, self.requests_per_minute - min_count), 0
            if strict_limit is not None and strict_count > strict_limit:
                return False, 0, max(0, self.requests_per_hour - hr_count)

            return (
                True,
                max(0, self.requests_per_minute - min_count),
                max(0, self.requests_per_hour - hr_count),
            )
        except Exception as exc:
            logger.warning("Redis rate-limit check failed, falling back to memory: %s", exc)
            return None

    # ── In-memory fallback ───────────────────────────────────

    def _sweep_memory(self, now: datetime, one_hr_ago: datetime) -> None:
        """Drop buckets of idle keys so per-user keys cannot grow without bound."""
        last = getattr(self, "_mem_swept", None)
        if last is not None and (now - last).total_seconds() < 60:
            return
        self._mem_swept = now
        for store, cutoff in ((self._mem_minute, now - timedelta(minutes=1)), (self._mem_hour, one_hr_ago)):
            for key in [k for k, v in store.items() if not v or v[-1] <= cutoff]:
                del store[key]

    def _check_memory(self, client_ip: str, path: str):
        """
        Fallback in-memory rate limiting (single-instance only).
        Returns (allowed, minute_remaining, hour_remaining).
        """
        now = datetime.now(timezone.utc)
        one_min_ago = now - timedelta(minutes=1)
        one_hr_ago = now - timedelta(hours=1)

        self._sweep_memory(now, one_hr_ago)

        # Prune stale entries
        self._mem_minute[client_ip] = [
            ts for ts in self._mem_minute[client_ip] if ts > one_min_ago
        ]
        self._mem_hour[client_ip] = [
            ts for ts in self._mem_hour[client_ip] if ts > one_hr_ago
        ]

        min_count = len(self._mem_minute[client_ip])
        hr_count = len(self._mem_hour[client_ip])

        if min_count >= self.requests_per_minute:
            return False, 0, max(0, self.requests_per_hour - hr_count)
        if hr_count >= self.requests_per_hour:
            return False, max(0, self.requests_per_minute - min_count), 0

        # Strict per-path limit
        strict_limit = _STRICT_RATE_LIMITS.get(path)
        if strict_limit is not None:
            path_key = f"{client_ip}:{path}"
            self._mem_minute[path_key] = [
                ts for ts in self._mem_minute.get(path_key, []) if ts > one_min_ago
            ]
            if len(self._mem_minute[path_key]) >= strict_limit:
                return False, 0, max(0, self.requests_per_hour - hr_count)
            self._mem_minute[path_key].append(now)

        self._mem_minute[client_ip].append(now)
        self._mem_hour[client_ip].append(now)

        return (
            True,
            max(0, self.requests_per_minute - min_count - 1),
            max(0, self.requests_per_hour - hr_count - 1),
        )

    def _retry_after_seconds(
        self, client_ip: str, path: str, minute_remaining: int, hour_remaining: int,
        *, distributed: bool, checked_at: float | None = None,
    ) -> int:
        """Wait for the binding budget, using the same windows as its counter."""
        if distributed:
            now = time.time()
            counter_time = now if checked_at is None else checked_at
            windows = []
            if minute_remaining == 0:
                windows.append(60)
            if hour_remaining == 0:
                windows.append(3600)
            # Redis may finish after the original minute/hour has rolled over.
            # Keep its original window: a slow check must not impose a new hour.
            waits = ((math.floor(counter_time / w) + 1) * w - now for w in windows)
            return max(1, math.ceil(max(waits, default=60)))

        now = datetime.now(timezone.utc)
        waits = []
        buckets = [
            (self._mem_minute.get(client_ip, []), self.requests_per_minute, 60),
            (self._mem_hour.get(client_ip, []), self.requests_per_hour, 3600),
        ]
        strict = _STRICT_RATE_LIMITS.get(path)
        if strict is not None:
            buckets.append((self._mem_minute.get(f"{client_ip}:{path}", []), strict, 60))
        for entries, limit, window in buckets:
            if limit > 0 and len(entries) >= limit:
                waits.append(window - (now - entries[-limit]).total_seconds())
        return max(1, math.ceil(max(waits, default=60)))

    # ── dispatch ─────────────────────────────────────────────

    # Paths exempt from rate limiting
    _EXEMPT_PATHS = {
        "/health", "/health/ready", "/ping",
        "/api/v1/health", "/api/v1/health/ready", "/api/v1/ping",
        "/docs", "/redoc", "/openapi.json",
        "/",
    }
    # Learner state is ai-service's per-turn read: one container IP for every learner, so a
    # per-IP budget throttled all of chat at once. The gateway 404s /api/v1/internal/ and the
    # route checks a service token, so nothing outside the compose network can reach it.
    _EXEMPT_PREFIXES = ("/email-assets/", "/api/v1/internal/learner-state/")

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Rate limit based on client IP with Redis → memory fallback."""
        if self.__class__._testing:
            return await call_next(request)

        # Skip preflight and exempt paths (health, docs, etc.)
        if request.method == "OPTIONS":
            return await call_next(request)
        if request.url.path in self._EXEMPT_PATHS:
            return await call_next(request)
        # Email images are fetched by Gmail's and Outlook's image proxies, which
        # share a few IPs across every recipient: counting them against one
        # client's budget turned a bulk send into broken images (429).
        if request.url.path.startswith(self._EXEMPT_PREFIXES):
            return await call_next(request)

        client_ip = self._client_ip(request)

        path = request.url.path
        if client_ip in self._allowlist() and not _is_sensitive_route(request.method, path):
            return await call_next(request)
        method = request.method
        if not _is_sensitive_route(method, path) and path not in _STRICT_RATE_LIMITS:
            client_ip = self._limit_key(request, client_ip)

        # Try Redis first, fallback to memory — except for sensitive routes,
        # which fail closed instead: a per-process memory fallback across
        # multiple worker replicas effectively multiplies the intended limit.
        checked_at = time.time()
        result = await self._check_redis(client_ip, path, checked_at)
        distributed = result is not None
        if result is None:
            if _is_sensitive_route(method, path):
                logger.error(
                    "Distributed rate limiter unavailable for sensitive route "
                    "%s %s — failing closed.", method, path
                )
                return self._unavailable_response()
            result = self._check_memory(client_ip, path)

        allowed, min_remaining, hr_remaining = result

        if not allowed:
            logger.warning("Rate limit exceeded for %s on %s", client_ip, path)
            retry_after = self._retry_after_seconds(
                client_ip, path, min_remaining, hr_remaining,
                distributed=distributed, checked_at=checked_at,
            )
            response = self._rate_limit_response(
                "Too many requests. Please try again later.",
                retry_after_seconds=retry_after,
            )
            response.headers["X-RateLimit-Limit-Minute"] = str(self.requests_per_minute)
            response.headers["X-RateLimit-Remaining-Minute"] = str(min_remaining)
            response.headers["X-RateLimit-Limit-Hour"] = str(self.requests_per_hour)
            response.headers["X-RateLimit-Remaining-Hour"] = str(hr_remaining)
            return response

        response = await call_next(request)
        response.headers["X-RateLimit-Limit-Minute"] = str(self.requests_per_minute)
        response.headers["X-RateLimit-Remaining-Minute"] = str(min_remaining)
        response.headers["X-RateLimit-Limit-Hour"] = str(self.requests_per_hour)
        response.headers["X-RateLimit-Remaining-Hour"] = str(hr_remaining)
        return response

    def _unavailable_response(self) -> JSONResponse:
        """503 for sensitive routes when the distributed limiter can't be reached."""
        error_response = ErrorResponse(
            error=ErrorDetail(
                code=ErrorCodes.RATE_LIMITED,
                message="Service temporarily unavailable. Please try again shortly.",
                details={"retry_after_seconds": 5},
            )
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_response.model_dump(mode="json"),
            headers={"Retry-After": "5"},
        )

    def _rate_limit_response(
        self, message: str, retry_after_seconds: int = 60,
    ) -> JSONResponse:
        """Return standardized rate limit error response."""
        error_response = ErrorResponse(
            error=ErrorDetail(
                code=ErrorCodes.RATE_LIMITED,
                message=message,
                details={"retry_after_seconds": retry_after_seconds}
            )
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=error_response.model_dump(mode="json"),
            headers={"Retry-After": str(retry_after_seconds)},
        )


class RequestLoggingMiddleware:
    """
    Request/Response logging middleware.
    Phase 5: Observability and monitoring.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_time = time.time()
        request = Request(scope)
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "Request: %s %s from %s", request.method, request.url.path,
                request.client.host if request.client else "unknown",
            )

        async def send_logged(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_code = message["status"]
                await record_request_error(request, status_code)
                duration_ms = (time.time() - start_time) * 1000
                # Healthy fast responses are in the gateway access log (same request id); the
                # backend keeps the ones worth a trace: errors and slow requests.
                level = logging.INFO if status_code >= 400 or duration_ms >= 1000 else logging.DEBUG
                if logger.isEnabledFor(level):
                    logger.log(
                        level, "Response: %s %s Status: %s Duration: %.2fms",
                        request.method, request.url.path, status_code, duration_ms,
                    )
                MutableHeaders(scope=message)["X-Response-Time"] = f"{duration_ms:.2f}ms"
            await send(message)

        try:
            await self.app(scope, receive, send_logged)
        except Exception as exc:
            duration_ms = (time.time() - start_time) * 1000
            logger.error(
                "Request failed: %s %s Duration: %.2fms Error: %s",
                request.method, request.url.path, duration_ms, exc,
            )
            raise


_INCOMING_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIDMiddleware:
    """
    Give each request an ID. A well-formed X-Request-ID from the gateway is kept so
    one id follows a request from the client through nginx to the backend and AI.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        import uuid

        incoming = Headers(scope=scope).get("x-request-id", "")
        request_id = incoming if _INCOMING_REQUEST_ID.match(incoming) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        set_request_id(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        await self.app(scope, receive, send_with_id)


class PrivateNetworkAccessMiddleware:
    """
    Handle Chrome's Private Network Access (CORS-RFC1918) for all requests.

    Chrome 94+ requires Access-Control-Allow-Private-Network: true header
    on BOTH the OPTIONS preflight AND the actual request response.
    Without this header on the actual request, Chrome blocks it with 'Failed to fetch'.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        wants_pna = (
            Headers(scope=scope).get("access-control-request-private-network") == "true"
            or scope["method"] == "OPTIONS"
        )
        if not wants_pna:
            await self.app(scope, receive, send)
            return

        async def send_with_pna(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Access-Control-Allow-Private-Network"] = "true"
            await send(message)

        await self.app(scope, receive, send_with_pna)


_NO_STORE_PATHS = frozenset({
    "/api/v1/auth/verify-email",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/forgot-password",
})


class SecurityHeadersMiddleware:
    """
    Middleware to add defense-in-depth secure security headers to all responses.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["X-XSS-Protection"] = "1; mode=block"
                if "Content-Security-Policy" not in headers:
                    headers["Content-Security-Policy"] = (
                        "default-src 'self'; frame-ancestors 'none'; object-src 'none';"
                    )
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                if path in _NO_STORE_PATHS:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ForwardedProtoMiddleware:
    """Respect x-forwarded-proto so the request scheme follows the reverse proxy."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            proto = Headers(scope=scope).get("x-forwarded-proto")
            if proto:
                scope["scheme"] = proto
        await self.app(scope, receive, send)


class RequestBodyLimitMiddleware:
    """Reject requests with bodies larger than `limit_for(path)`."""

    def __init__(self, app: ASGIApp, limit_for: Callable[[str], int]) -> None:
        self.app = app
        self.limit_for = limit_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self.limit_for(scope["path"])
        content_length = Headers(scope=scope).get("content-length")
        try:
            declared_length = int(content_length) if content_length else None
        except ValueError:
            await JSONResponse(status_code=400, content={"detail": "Invalid Content-Length"})(scope, receive, send)
            return
        too_large = JSONResponse(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            content={"detail": "Request body too large"},
        )
        if declared_length is not None and declared_length > limit:
            await too_large(scope, receive, send)
            return
        if scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        class _RequestBodyTooLarge(Exception):
            pass

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _RequestBodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _RequestBodyTooLarge:
            if started:
                raise
            await too_large(scope, receive, send)
