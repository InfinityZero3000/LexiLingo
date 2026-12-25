"""Authentication helpers for user-facing AI routes."""

from __future__ import annotations

import hmac
import logging
import os
from typing import Any, Optional

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from api.core.auth_revocation import revocation_reason

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)

_admin_key_header = APIKeyHeader(name="X-Admin-Api-Key", auto_error=False)


async def verify_internal_admin_key(
    provided: str | None = Security(_admin_key_header),
) -> None:
    """Shared secret for backend-service calling ai-service internals."""
    expected = os.getenv("AI_ADMIN_API_KEY", "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI_ADMIN_API_KEY is not configured",
        )
    if not provided or not hmac.compare_digest(provided.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin API key",
        )


class AuthenticatedUser(BaseModel):
    """Authenticated user claims resolved from a verified token."""

    user_id: str
    token_type: str = "access"
    claims: dict[str, Any]


def _jwt_secret() -> str:
    # The backend signs access tokens with SECRET_KEY. The AI service must
    # verify with that exact same deployment secret.
    return os.getenv("SECRET_KEY", "")

def _jwt_algorithm() -> str:
    return os.getenv("AI_JWT_ALGORITHM", os.getenv("ALGORITHM", "HS256"))


def _jwt_leeway_seconds() -> int:
    raw = os.getenv("AI_JWT_LEEWAY_SECONDS", "15").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 15


def _decode_backend_jwt(token: str) -> Optional[dict[str, Any]]:
    secret = _jwt_secret()
    if not secret:
        logger.error("JWT secret is not configured for AI service")
        return None

    try:
        audience = os.getenv("AI_JWT_AUDIENCE", "lexilingo-services").strip()
        issuer = os.getenv("AI_JWT_ISSUER", "lexilingo-backend").strip()
        payload = jwt.decode(
            token,
            secret,
            algorithms=[_jwt_algorithm()],
            audience=audience,
            issuer=issuer,
            leeway=_jwt_leeway_seconds(),
            options={"verify_iat": False},
        )
    except jwt.PyJWTError:
        return None

    sub = payload.get("sub")
    if not sub:
        return None

    if payload.get("type") != "access":
        return None

    return payload


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AuthenticatedUser:
    """Resolve the current user from Authorization Bearer token."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
        )

    token = credentials.credentials.strip()
    payload = _decode_backend_jwt(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )

    reason = await revocation_reason(token, str(payload.get("sub")), payload.get("iat"))
    if reason:
        logger.info("Rejected %s token for user %s", reason, payload.get("sub"))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )

    from api.services.production_telemetry import bind_actor

    bind_actor(str(payload.get("sub")))
    return AuthenticatedUser(
        user_id=str(payload.get("sub")),
        token_type=str(payload.get("type") or "access"),
        claims=payload,
    )


def enforce_user_scope(
    current_user: AuthenticatedUser,
    requested_user_id: str | None,
) -> str:
    """Ensure path/body user_id cannot escape the authenticated identity."""
    normalized = (requested_user_id or "").strip()
    if normalized in {"", "demo_user", "anonymous", "unknown"}:
        return current_user.user_id

    if requested_user_id and str(requested_user_id) != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: user scope mismatch",
        )
    return current_user.user_id


def assert_session_owner(session: Any, current_user: AuthenticatedUser) -> None:
    """The one ownership rule for every chat session (lexi, topic, chat): fail closed.

    A session with no owner is refused, not shared — an ownerless row used to be
    readable and writable by any signed-in user.
    """
    owner = str((session or {}).get("user_id") or "")
    if not owner or owner != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: session ownership mismatch",
        )
