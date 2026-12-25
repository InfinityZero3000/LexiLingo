"""
FastAPI dependencies

Reusable dependencies for authentication, authorization, and RBAC
"""

import uuid
from typing import Any, Optional

import anyio
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.core.database import get_db, release_read_transaction
from app.core.refusal import refusal
from app.core.permissions import ACTION_BY_METHOD
from app.core.security import decode_token, is_locally_issued_token, password_still_matches
from app.core.token_blacklist import TokenBlacklist
from app.core.firebase_auth import verify_firebase_token, get_or_create_user_from_claims
from app.models.rbac import Permission, Role, RolePermission
from app.models.user import User

# HTTP Bearer token scheme
security = HTTPBearer()
optional_security = HTTPBearer(auto_error=False)

# Authentication needs the role row (slug, level) but never its permission list: guards query
# permissions themselves. Loading them cost two extra SELECTs on every authenticated request.
_AUTH_USER_LOAD = joinedload(User.role).noload(Role.permissions)


def _request_token_payload(request: Request | None, token: str) -> dict[str, Any] | None:
    cached = getattr(request.state, "_verified_bearer", None) if request is not None else None
    if cached is not None and cached[0] == token and cached[1] is not None:
        return cached[1]
    return decode_token(token)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
    request: Request = None,
) -> User:
    """
    Get current authenticated user from JWT token (REQUIRED).
    
    Usage in routes:
        @router.get("/me")
        async def get_me(current_user: User = Depends(get_current_user)):
            return current_user
    """
    token = credentials.credentials
    if await TokenBlacklist.is_blacklisted(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token"
        )
    
    # 1) Try local JWT (backward compatibility)
    payload = _request_token_payload(request, token)
    if payload and payload.get("type") == "access" and (sub := payload.get("sub")):
        try:
            # Convert string to UUID for query
            user_id = uuid.UUID(sub) if isinstance(sub, str) else sub
            result = await db.execute(
                select(User).where(User.id == user_id).options(_AUTH_USER_LOAD)
            )
            user = result.scalar_one_or_none()
            if user and user.is_active and password_still_matches(payload, user.hashed_password):
                await release_read_transaction(db)
                user.signed_in_with = payload.get("amr")
                user.authenticated_at = payload.get("auth_time")
                return user
        except (ValueError, TypeError):
            pass  # Invalid UUID format, try Firebase next

    # Our own token that did not validate (expired, wrong type, unknown user):
    # Firebase can never accept it, so skip the remote verification. Expired
    # access tokens are the common case and used to pay for it on every request.
    if is_locally_issued_token(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token"
        )

    # 2) Try Firebase ID token
    claims = await anyio.to_thread.run_sync(verify_firebase_token, token)
    if claims:
        try:
            user = await get_or_create_user_from_claims(db, claims)
            if user and user.is_active:
                # Ensure role relationship is eagerly loaded to avoid async lazy-load
                # errors when response serializers access role_slug/role_level.
                result = await db.execute(
                    select(User)
                    .where(User.id == user.id)
                    .options(_AUTH_USER_LOAD)
                )
                loaded = result.scalar_one_or_none() or user
                # A raw Firebase token: no session this backend issued.
                loaded.signed_in_with = None
                loaded.authenticated_at = claims.get("auth_time")
                return loaded
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token"
            )
    
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication token"
    )


async def get_current_verified_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Signed in AND email verified.

    Unverified accounts can sign in and learn. This guards what a throwaway signup could
    farm or abuse: referral pay-outs and spending gems.
    """
    if not current_user.is_verified:
        raise refusal(
            status.HTTP_403_FORBIDDEN,
            "Verify your email to use this.",
            {"reason": "email_unverified"},
        )
    return current_user


async def get_current_user_optional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(optional_security),
    db: AsyncSession = Depends(get_db),
    request: Request = None,
) -> Optional[User]:
    """
    Get current authenticated user if token is provided (OPTIONAL).
    Returns None if no token or invalid token.
    
    Usage in routes for public endpoints with optional auth:
        @router.get("/courses")
        async def get_courses(current_user: Optional[User] = Depends(get_current_user_optional)):
            # current_user will be None if not authenticated
            pass
    """
    if not credentials:
        return None
    
    token = credentials.credentials
    if await TokenBlacklist.is_blacklisted(token):
        return None
    
    # 1) Try local JWT
    payload = _request_token_payload(request, token)
    if payload and payload.get("type") == "access" and (sub := payload.get("sub")):
        try:
            # Convert string to UUID for query
            user_id = uuid.UUID(sub) if isinstance(sub, str) else sub
            result = await db.execute(
                select(User).where(User.id == user_id).options(_AUTH_USER_LOAD)
            )
            user = result.scalar_one_or_none()
            if user and user.is_active and password_still_matches(payload, user.hashed_password):
                await release_read_transaction(db)
                return user
        except (ValueError, TypeError):
            pass  # Invalid UUID format, try Firebase next

    # Same short-circuit as the required dependency above.
    if is_locally_issued_token(token):
        return None

    # 2) Try Firebase ID token
    claims = await anyio.to_thread.run_sync(verify_firebase_token, token)
    if claims:
        try:
            user = await get_or_create_user_from_claims(db, claims)
            if user and user.is_active:
                # Keep behavior consistent with required auth dependency.
                result = await db.execute(
                    select(User)
                    .where(User.id == user.id)
                    .options(_AUTH_USER_LOAD)
                )
                loaded = result.scalar_one_or_none() or user
                await release_read_transaction(db)
                return loaded
        except ValueError:
            pass  # Invalid token, return None
    
    # 3) Invalid/unrecognized credentials — return None (optional auth contract)
    return None


# ── RBAC Guards ───────────────────────────────────────────


def _get_user_role_level(user: User) -> int:
    """Get the role level for a user. Defaults to 0 (regular user)."""
    if hasattr(user, "role_level"):
        return user.role_level
    if user.role and hasattr(user.role, "level"):
        return user.role.level
    return 0


def has_google_admin_session(user: User) -> bool:
    """Admins sign in with Google only. A password, Facebook or emailed-link session,
    a raw Firebase token, or a token from before sign-in methods were recorded, gives
    the account's learner side only."""
    return getattr(user, "signed_in_with", None) == "google"


def _require_backend_session(user: User) -> None:
    if not has_google_admin_session(user):
        raise refusal(
            status.HTTP_403_FORBIDDEN,
            "Admin features need a Google sign-in. Sign out, then sign in with Google.",
            {"reason": "google_sign_in_required"},
        )


async def get_current_admin(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Require admin or super_admin role.
    
    Usage:
        @router.post("/admin/courses")
        async def create_course(admin: User = Depends(get_current_admin)):
            ...
    """
    role_level = _get_user_role_level(current_user)
    if role_level < 1:  # admin=1, super_admin=2
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    _require_backend_session(current_user)
    request.state.admin_actor_id = current_user.id
    return current_user

async def _has_permission(db: AsyncSession, user: User, slugs: tuple[str, ...]) -> bool:
    if _get_user_role_level(user) >= 2:
        return True
    if not getattr(user, "role_id", None):
        return False
    found = await db.execute(
        select(Permission.slug)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == user.role_id, Permission.slug.in_(slugs))
        .limit(1)
    )
    return found.first() is not None


def require_permission(slug: str, *alternatives: str):
    """Allow an admin with any listed permission (or its resource manage grant)."""
    slugs = (slug, *alternatives)
    accepted = tuple(dict.fromkeys(
        grant for action in slugs for grant in (action, f"{action.split(':', 1)[0]}:manage")
    ))

    async def dependency(
        current_user: User = Depends(get_current_admin),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if not await _has_permission(db, current_user, accepted):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Permission required: " + " or ".join(slugs))
        return current_user

    return dependency


def require_resource(resource: str):
    """Like require_permission, with the action taken from the HTTP method (GET read, POST create...)."""

    async def dependency(
        request: Request,
        current_user: User = Depends(get_current_admin),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        slug = f"{resource}:{ACTION_BY_METHOD.get(request.method, 'update')}"
        if not await _has_permission(db, current_user, (slug, f"{resource}:manage")):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=f"Permission required: {slug}")
        return current_user

    return dependency


async def get_current_super_admin(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Require super_admin role only.
    
    Usage:
        @router.delete("/admin/users/{id}")
        async def delete_user(super_admin: User = Depends(get_current_super_admin)):
            ...
    """
    role_level = _get_user_role_level(current_user)
    if role_level < 2:  # super_admin=2
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super admin privileges required",
        )
    _require_backend_session(current_user)
    request.state.admin_actor_id = current_user.id
    return current_user


async def require_premium(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Require an active `premium` entitlement, verified server-side.

    The Flutter client also gates premium UI from the local RevenueCat SDK, which a
    patched build controls; this is the boundary. `EntitlementService.is_active` reads
    the row the backend synced (REST or webhook) and honours `expires_at`. Refuses 403
    with `error.details.reason = "premium_required"`. No route uses it yet, and the app has
    no handler for that refusal; add one (open the paywall) with the first gated route.
    """
    from app.services.entitlement_service import EntitlementService

    if not await EntitlementService.is_active(db, current_user.id):
        raise refusal(
            status.HTTP_403_FORBIDDEN,
            "An active premium subscription is required.",
            {"reason": "premium_required"},
        )
    return current_user
