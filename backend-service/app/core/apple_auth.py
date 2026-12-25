"""Sign in with Apple: verify an identity token against Apple's published keys."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
from typing import Any

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

logger = logging.getLogger(__name__)

APPLE_ISSUER = "https://appleid.apple.com"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
LEEWAY_SECONDS = 60
JWKS_TTL_SECONDS = 24 * 3600
# An unknown kid refetches the keys (Apple rotates them), but at most this often, so a
# stream of forged kids cannot turn every request into a call to Apple.
UNKNOWN_KID_REFETCH_SECONDS = 60
JWKS_TIMEOUT_SECONDS = 5.0
# After a failed fetch, requests are answered from the cache (even stale) or refused at
# once for this long, so an Apple outage does not send every sign-in to Apple again.
FETCH_FAILURE_COOLDOWN_SECONDS = 60


class AppleTokenError(Exception):
    """The identity token is not a valid Apple token for this app."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AppleKeysUnavailable(Exception):
    """Apple's key set could not be fetched and no cached key matches."""


async def fetch_apple_jwks() -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=JWKS_TIMEOUT_SECONDS) as client:
        response = await client.get(APPLE_JWKS_URL)
        response.raise_for_status()
        data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("keys"), list) or not data["keys"]:
        raise ValueError("Apple JWKS body is not an object with a non-empty keys list")
    return [jwk for jwk in data["keys"] if isinstance(jwk, dict)]


class AppleKeyCache:
    def __init__(self) -> None:
        self._keys: dict[str, Any] = {}
        self._fetched_at: float | None = None
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()

    def clear(self) -> None:
        self._keys = {}
        self._fetched_at = None
        self._failed_at = None

    def _fresh(self, now: float) -> bool:
        return self._fetched_at is not None and now - self._fetched_at < JWKS_TTL_SECONDS

    async def key_for(self, kid: str) -> Any:
        now = time.monotonic()
        if kid in self._keys and self._fresh(now):
            return self._keys[kid]
        async with self._lock:
            now = time.monotonic()
            if kid in self._keys and self._fresh(now):
                return self._keys[kid]
            if self._failed_at is not None and now - self._failed_at < FETCH_FAILURE_COOLDOWN_SECONDS:
                if kid in self._keys:
                    return self._keys[kid]
                raise AppleKeysUnavailable()
            recently = self._fetched_at is not None and now - self._fetched_at < UNKNOWN_KID_REFETCH_SECONDS
            if recently and self._fresh(now):
                raise AppleTokenError("unknown_kid")
            try:
                jwks = await fetch_apple_jwks()
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Apple JWKS fetch failed: %s", exc)
                self._failed_at = now
                if kid in self._keys:
                    return self._keys[kid]
                raise AppleKeysUnavailable() from exc
            keys: dict[str, Any] = {}
            for jwk in jwks:
                if jwk.get("kty") != "RSA" or not jwk.get("kid"):
                    continue
                try:
                    keys[jwk["kid"]] = RSAAlgorithm.from_jwk(jwk)
                except (jwt.InvalidKeyError, ValueError, KeyError):
                    logger.warning("Skipping unreadable Apple JWK kid=%s", jwk.get("kid"))
            self._keys = keys
            self._fetched_at = now
            self._failed_at = None
            if kid not in keys:
                raise AppleTokenError("unknown_kid")
            return keys[kid]


_cache = AppleKeyCache()


def hash_nonce(raw_nonce: str) -> str:
    return hashlib.sha256(raw_nonce.encode("utf-8")).hexdigest()


def claim_is_true(value: Any) -> bool:
    """Apple sends booleans as JSON booleans or as the strings "true"/"false"."""
    return value is True or (isinstance(value, str) and value.lower() == "true")


async def verify_apple_identity_token(
    identity_token: str,
    *,
    raw_nonce: str,
    client_ids: list[str],
    cache: AppleKeyCache | None = None,
) -> dict[str, Any]:
    """The token's claims, or AppleTokenError / AppleKeysUnavailable."""
    if not client_ids:
        raise AppleTokenError("not_configured")
    if not raw_nonce:
        raise AppleTokenError("nonce_missing")
    try:
        header = jwt.get_unverified_header(identity_token)
    except jwt.PyJWTError as exc:
        raise AppleTokenError("malformed") from exc
    if header.get("alg") != "RS256":
        raise AppleTokenError("bad_alg")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise AppleTokenError("kid_missing")

    key = await (cache or _cache).key_for(kid)
    try:
        claims = jwt.decode(
            identity_token,
            key,
            algorithms=["RS256"],
            audience=client_ids,
            issuer=APPLE_ISSUER,
            leeway=LEEWAY_SECONDS,
            options={"require": ["iss", "aud", "exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppleTokenError("expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise AppleTokenError("bad_audience") from exc
    except jwt.InvalidIssuerError as exc:
        raise AppleTokenError("bad_issuer") from exc
    except jwt.PyJWTError as exc:
        raise AppleTokenError("invalid") from exc

    iat = claims.get("iat")
    if not isinstance(iat, (int, float)) or iat > time.time() + LEEWAY_SECONDS:
        raise AppleTokenError("bad_iat")
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(nonce, hash_nonce(raw_nonce)):
        raise AppleTokenError("bad_nonce")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise AppleTokenError("sub_missing")
    return claims
