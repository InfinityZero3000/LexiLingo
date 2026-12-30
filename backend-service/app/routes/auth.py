"""
Authentication Routes
"""
import logging
import asyncio
import hashlib
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError


from app.core.learner_time import timezone_fields
from app.core.database import get_db, release_read_transaction
from app.core.config import settings
from app.core.dependencies import get_current_user, has_google_admin_session
from app.core.firebase_auth import revoke_all_refresh_tokens as _revoke_all_refresh_tokens
from app.core import login_lockout
from app.core.refusal import refusal
from app.core.session_cookie import (
    COOKIE_NAME,
    clear_refresh_cookie,
    require_admin_web_origin,
    set_refresh_cookie,
)
from app.core.redis import RedisClient
from app.core.security import (
    password_still_matches,
    get_password_hash,
    get_password_hash_async,
    create_user_access_token,
    decode_token,
    verify_password_async,
)
from app.core.token_blacklist import SessionCut, TokenBlacklist
from app.services.admin_audit import build_audit_log, record_admin_action
from app.services.user_lookup import find_user_by_email, normalize_email
from app.models.user import User
from app.services.cefr_level_service import level_verified
from app.services.rank_service import rank_proficiency_level
from app.services.email_service import EmailService
from app.services.auth_service import (
    register_user,
    authenticate_user,
    issue_refresh_token,
    refresh_lifetime_days,
    find_refresh_token,
    revoke_refresh_family,
    issue_token_pair,
    is_registrant,
    lock_signed_in_user,
    replace_unproven_credentials,
)
from app.schemas.auth import (
    RegisterRequest, LoginRequest, LoginResponse, RefreshTokenRequest, TokenResponse,
    ChangePasswordRequest, GoogleLoginRequest, AppleLoginRequest, FacebookLoginRequest, FacebookLinkRequest, ForgotPasswordRequest,
    ResetPasswordRequest, VerifyEmailRequest, RegisterResponse, VerifyEmailResponse, LogoutRequest,
    ChangeUnverifiedEmailRequest,
)
from app.schemas.user import UserResponse, lexi_reply_language_of
from app.schemas.common import MessageResponse, ErrorCodes

logger = logging.getLogger(__name__)
router = APIRouter()

_VERIFICATION_RESEND_COOLDOWN_SECONDS = 60
_VERIFICATION_RESEND_WINDOW_SECONDS = 3600
_VERIFICATION_RESEND_MAX_PER_WINDOW = 5
_VERIFICATION_RESEND_KEY_PREFIX = "auth:verification-resend:"
_VERIFICATION_RESEND_QUOTA_PREFIX = "auth:verification-resend-quota:"
_verification_resend_cooldowns: dict[str, float] = {}
_verification_resend_history: dict[str, list[float]] = {}
_verification_resend_lock = asyncio.Lock()


async def _claim_verification_resend_cooldown(email: str) -> bool:
    """Enforce recipient cooldown and rolling-hour quota atomically."""
    normalized = email.strip().lower()
    recipient_id = hashlib.sha256(normalized.encode()).hexdigest()
    key = f"{_VERIFICATION_RESEND_KEY_PREFIX}{recipient_id}"
    redis = await RedisClient.get_instance()
    if redis is not None:
        now_ms = int(time.time() * 1000)
        result = await redis.eval(
            """
            redis.call("ZREMRANGEBYSCORE", KEYS[2], "-inf", ARGV[1] - ARGV[2])
            if redis.call("ZCARD", KEYS[2]) >= tonumber(ARGV[3]) then
                return 0
            end
            if not redis.call("SET", KEYS[1], "1", "EX", ARGV[4], "NX") then
                return 0
            end
            redis.call("ZADD", KEYS[2], ARGV[1], ARGV[5])
            redis.call("EXPIRE", KEYS[2], math.ceil(ARGV[2] / 1000))
            return 1
            """,
            2,
            key,
            f"{_VERIFICATION_RESEND_QUOTA_PREFIX}{recipient_id}",
            now_ms,
            _VERIFICATION_RESEND_WINDOW_SECONDS * 1000,
            _VERIFICATION_RESEND_MAX_PER_WINDOW,
            _VERIFICATION_RESEND_COOLDOWN_SECONDS,
            f"{now_ms}:{secrets.token_hex(8)}",
        )
        return int(result) == 1

    # Test/dev fallback. In production the middleware marks this endpoint as
    # sensitive and fails closed before reaching this branch if Redis is down.
    async with _verification_resend_lock:
        now = time.monotonic()
        expires_at = _verification_resend_cooldowns.get(recipient_id, 0)
        recent = [
            sent_at
            for sent_at in _verification_resend_history.get(recipient_id, [])
            if sent_at > now - _VERIFICATION_RESEND_WINDOW_SECONDS
        ]
        _verification_resend_history[recipient_id] = recent
        if (
            expires_at > now
            or len(recent) >= _VERIFICATION_RESEND_MAX_PER_WINDOW
        ):
            return False
        _verification_resend_cooldowns[recipient_id] = (
            now + _VERIFICATION_RESEND_COOLDOWN_SECONDS
        )
        recent.append(now)
        return True


def _safe_str(value, default: str) -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _build_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        username=user.username,
        display_name=user.display_name,
        native_language=_safe_str(getattr(user, "native_language", None), "vi"),
        target_language=_safe_str(getattr(user, "target_language", None), "en"),
        lexi_reply_language=lexi_reply_language_of(
            getattr(user, "lexi_reply_language", None)
        ),
        level=_safe_str(getattr(user, "level", None), "A1"),
        avatar_url=getattr(user, "avatar_url", None),
        is_active=bool(getattr(user, "is_active", True)),
        is_verified=bool(getattr(user, "is_verified", False)),
        can_correct_email=bool(getattr(user, "can_correct_email", False)),
        is_onboarding_completed=bool(
            getattr(user, "is_onboarding_completed", False)
        ),
        created_at=getattr(user, "created_at", datetime.now(timezone.utc)),
        last_login=getattr(user, "last_login", None),
        cefr_level=_safe_str(
            getattr(user, "cefr_level", None) or getattr(user, "level", None),
            "A1",
        ),
        certified_level=rank_proficiency_level(user),
        level_verified=level_verified(user),
        total_xp=int(getattr(user, "total_xp", 0) or 0),
        numeric_level=int(getattr(user, "numeric_level", 1) or 1),
        rank=_safe_str(getattr(user, "rank", None), "bronze"),
        **timezone_fields(user),
        role_id=getattr(user, "role_id", None),
        role_slug=_safe_str(getattr(user, "role_slug", None), "user"),
        role_level=int(getattr(user, "role_level", 0) or 0),
        is_admin=bool(getattr(user, "is_admin", False)),
        is_super_admin=bool(getattr(user, "is_super_admin", False)),
        admin_access=bool(getattr(user, "is_admin", False)) and has_google_admin_session(user),
    )

# Pre-computed bcrypt hash used when a login email is not found.
# Always running bcrypt ensures the response time is the same whether the email
# exists or not, preventing user enumeration via timing side-channels.
_DUMMY_HASH: str = get_password_hash("_lexilingo_timing_normalization_placeholder_")



async def _audit_admin_login(
    db: AsyncSession, http_request: Request, outcome: str, user=None, email: str | None = None, via: str = "password"
) -> None:
    """Admin sign-ins, including refusals, are committed on their own: a refusal raises right after."""
    try:
        record_admin_action(
            db, user, "login" if outcome == "ok" else f"login_{outcome}", "auth",
            str(user.id) if user is not None else email,
            {"email": email or getattr(user, "email", None), "via": via},
            http_request,
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("Admin login audit row not written", exc_info=True)


def _email_verification_token(user: User) -> str:
    # One builder for register and resend: register once built its own payload without
    # "purpose", and /verify-email rejected every link it ever mailed.
    from app.core.security import create_verification_token
    return create_verification_token(
        {"sub": str(user.id), "email": user.email, "purpose": "email_verify"},
        expires_minutes=settings.EMAIL_VERIFICATION_TTL_DAYS * 24 * 60,
    )


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(
    request: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    if await find_user_by_email(db, request.email):
        raise refusal(status.HTTP_409_CONFLICT, "Email already registered", code=ErrorCodes.AUTH_EMAIL_TAKEN)
    if (await db.execute(select(User).where(User.username == request.username))).scalar_one_or_none():
        raise refusal(status.HTTP_409_CONFLICT, "Username already taken", code=ErrorCodes.AUTH_USERNAME_TAKEN)

    try:
        user = await register_user(db, request)
    except IntegrityError:
        await db.rollback()
        if await find_user_by_email(db, request.email):
            raise refusal(status.HTTP_409_CONFLICT, "Email already registered", code=ErrorCodes.AUTH_EMAIL_TAKEN)
        raise refusal(status.HTTP_409_CONFLICT, "Username already taken", code=ErrorCodes.AUTH_USERNAME_TAKEN)

    queued = False
    skipped = EmailService.precheck(user.email, credentials=True)
    if skipped is not None:
        logger.warning(
            "Verification email not queued for user %s (%s): %s", user.id, skipped.status.value, skipped.reason
        )
    else:
        background_tasks.add_task(
            EmailService.send_verification_email,
            user.email,
            _email_verification_token(user),
            user.display_name,
            request.locale or user.native_language,
        )
        queued = True

    return RegisterResponse(**_build_user_response(user).model_dump(), verification_email_queued=queued)


@router.post("/resend-verification")
async def resend_verification_email(
    body: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Resend email verification link."""
    can_send = await _claim_verification_resend_cooldown(body.email)
    user = await find_user_by_email(db, body.email)
    # Always return 200 to avoid email enumeration
    if can_send and user and not user.is_verified:
        try:
            token = _email_verification_token(user)
            background_tasks.add_task(
                EmailService.send_verification_email,
                user.email,
                token,
                user.display_name,
                user.native_language,
            )
        except Exception as exc:
            logger.warning("Could not schedule verification email: %s", exc)
    return {"message": "If your email is registered and unverified, a verification link has been sent."}


@router.post("/change-unverified-email", response_model=UserResponse)
async def change_unverified_email(
    body: ChangeUnverifiedEmailRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Serialize with verification: a link must not verify the address while it
    # is being corrected. Refresh the identity-map row after taking the lock.
    user = (await db.execute(
        select(User).where(User.id == current_user.id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="User account is inactive")
    if not user.can_correct_email:
        raise HTTPException(status_code=403, detail="Only unverified password accounts can correct their email")
    await login_lockout.ensure_not_locked(user.email)
    if not await verify_password_async(body.current_password, user.hashed_password):
        retry_after = await login_lockout.record_failure(user.email)
        if retry_after:
            raise login_lockout.locked_response(retry_after)
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    await login_lockout.reset(user.email)
    new_email = normalize_email(body.email)
    existing = await find_user_by_email(db, new_email)
    if existing is not None and existing.id != user.id:
        raise refusal(409, "Email already registered", code=ErrorCodes.AUTH_EMAIL_TAKEN)
    user.email = new_email
    user.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise refusal(409, "Email already registered", code=ErrorCodes.AUTH_EMAIL_TAKEN)
    await db.refresh(user)
    return _build_user_response(user)


@router.post("/resend-verification/me", response_model=MessageResponse)
async def resend_current_user_verification_email(
    current_user: User = Depends(get_current_user),
):
    """Report SMTP acceptance to the owner; public resend stays non-enumerating."""
    if not current_user.is_active:
        raise HTTPException(status_code=403, detail="User account is inactive")
    if current_user.is_verified:
        raise HTTPException(status_code=400, detail="Email is already verified")
    if EmailService.precheck(current_user.email, credentials=True) is not None:
        raise HTTPException(status_code=503, detail="Unable to send verification email. Please try again later.")
    # The account budget survives changing the recipient, preventing email
    # correction from becoming a way to send to unlimited addresses.
    if not await _claim_verification_resend_cooldown(f"account:{current_user.id}"):
        raise HTTPException(status_code=429, detail="Too many verification requests. Please try again later.")
    if not await _claim_verification_resend_cooldown(current_user.email):
        raise HTTPException(status_code=429, detail="Too many verification requests. Please try again later.")
    try:
        sent = await EmailService.send_verification_email(
            current_user.email, _email_verification_token(current_user),
            current_user.display_name, current_user.native_language,
        )
    except Exception:
        logger.warning("Verification email delivery could not be completed")
        sent = False
    if not sent:
        raise HTTPException(status_code=503, detail="Unable to send verification email. Please try again later.")
    return MessageResponse(message="Verification email has been sent.")


@router.post("/login", response_model=LoginResponse)
async def login(
    request: LoginRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    await login_lockout.ensure_not_locked(request.email)
    user = await authenticate_user(db, request.email, request.password, _DUMMY_HASH)
    if not user:
        retry_after = await login_lockout.record_failure(request.email)
        if retry_after:
            raise login_lockout.locked_response(retry_after)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    await login_lockout.reset(request.email)
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")
    # An unverified account may sign in and learn: blocking login until the link was opened
    # lost the learners who never opened it. What a throwaway signup could farm (referral
    # pay-outs, spending gems) needs get_current_verified_user instead, and the app keeps
    # asking for verification with a banner. Admin login still requires it.

    user_id = str(user.id)
    username = user.username
    email = user.email
    role = user.role_slug if hasattr(user, "role_slug") else "user"
    hashed_password = user.hashed_password

    try:
        user.last_login = datetime.now(timezone.utc)
        await db.commit()
    except Exception:
        await db.rollback()

    access_token, refresh_token = await issue_token_pair(db, uuid.UUID(user_id), hashed_password, method="password")

    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user_id=user_id,
        username=username,
        email=email,
        role=role,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    request: RefreshTokenRequest,
    http_request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Refresh access token using refresh token.
    """
    from app.core.security import decode_token

    presented = request.refresh_token
    if request.session == "cookie":
        require_admin_web_origin(http_request)
        # A token in the body wins: that is a session moving from the old storage.
        presented = presented or http_request.cookies.get(COOKIE_NAME)
    if not presented:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token"
        )

    # Decode refresh token
    payload = decode_token(presented)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token"
        )
    
    # Verify token type
    token_type = payload.get("type")
    if token_type != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type - expected refresh token"
        )
    
    db_token = await find_refresh_token(db, presented, for_update=True)

    if not db_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )

    now = datetime.now(timezone.utc)
    within_grace = (
        db_token.is_used
        and not db_token.is_revoked
        and db_token.rotated_at is not None
        and db_token.expires_at > now
        and (now - db_token.rotated_at).total_seconds() <= settings.REFRESH_REUSE_GRACE_SECONDS
    )
    if within_grace:
        # Two tabs, or a retry after a lost response: not an attack, keep the family alive.
        logger.info("Refresh token reused within grace: family %s", db_token.family_id)
    elif db_token.is_used or db_token.is_revoked:
        # A rotated token was presented again: one of its holders is not the owner.
        await revoke_refresh_family(db, db_token)
        await db.commit()
        logger.warning(
            "Refresh token reuse: family %s revoked for user %s", db_token.family_id, db_token.user_id
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )

    if db_token.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload"
        )

    try:
        user_id = uuid.UUID(user_id_str) if isinstance(user_id_str, str) else user_id_str
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload"
        )

    # Verify user exists
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive"
        )
    if not password_still_matches(payload, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )

    # Unverified accounts may keep their session, as at /login; see the note there.

    # A promoted account still holds the long window it was issued as a learner, and a shortened
    # setting does not shorten tokens already issued. For admin roles the issue date decides.
    window_days = await refresh_lifetime_days(db, user.id)
    if window_days < settings.REFRESH_TOKEN_EXPIRE_DAYS:
        issued_at = db_token.created_at
        if issued_at is not None and issued_at.tzinfo is None:
            issued_at = issued_at.replace(tzinfo=timezone.utc)
        if issued_at is not None and now - issued_at > timedelta(days=window_days):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token"
            )

    if not within_grace:
        db_token.is_used = True
        db_token.rotated_at = now
    
    # Create new tokens
    auth_time, amr = payload.get("auth_time"), payload.get("amr")
    access_token = create_user_access_token(
        user.id, user.hashed_password, auth_time=auth_time, amr=amr
    )
    new_refresh_token = await issue_refresh_token(
        db, user.id, user.hashed_password, db_token.family_id, commit=False, auth_time=auth_time, amr=amr
    )
    await db.commit()

    if request.session == "cookie":
        set_refresh_cookie(response, new_refresh_token, window_days)
        new_refresh_token = ""

    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh_token,
        token_type="bearer"
    )


@router.get("/me", response_model=UserResponse)
async def get_current_user_via_auth(
    current_user: User = Depends(get_current_user)
):
    """
    Get current user profile via /auth/me endpoint.
    
    Note: This is an alias for /users/me for backward compatibility.
    Requires authentication.
    """
    return _build_user_response(current_user)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: LogoutRequest,
    http_request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
    authorization: str | None = Header(default=None),
):
    """
    Logout user.
    """
    presented = request.refresh_token
    if request.session == "cookie":
        require_admin_web_origin(http_request)
        presented = presented or http_request.cookies.get(COOKIE_NAME)
        clear_refresh_cookie(response)

    if presented:
        # FIX: Revoke token in DB
        db_token = await find_refresh_token(db, presented)
        if db_token:
            await revoke_refresh_family(db, db_token)
            await db.commit()

    if authorization and authorization.lower().startswith("bearer "):
        access_token = authorization.split(" ", 1)[1].strip()
        payload = decode_token(access_token)
        if payload and payload.get("type") == "access":
            exp = payload.get("exp")
            expires_at = (
                datetime.fromtimestamp(exp, timezone.utc)
                if isinstance(exp, (int, float))
                else None
            )
            await TokenBlacklist.add(
                access_token,
                expires_at=expires_at,
                user_id=str(payload.get("sub") or ""),
            )

    return MessageResponse(
        message="Logged out successfully",
        detail="Session revoked and refresh token invalidated."
    )


@router.post("/google", response_model=LoginResponse)
async def google_login(
    request: GoogleLoginRequest,
    http_request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Login or register with Google OAuth.
    
    - Verifies Google ID token
    - Creates new user if not exists
    - Returns JWT tokens
    """
    from app.core.security import verify_google_token
    from app.core.firebase_auth import verify_firebase_token, get_or_create_user_from_claims
    from app.core.config import settings

    use_cookie = request.session == "cookie" and request.source == "admin"
    if use_cookie:
        require_admin_web_origin(http_request)

    # Select the correct Client ID based on source
    if request.source == "admin":
        audience = settings.GOOGLE_ADMIN_CLIENT_ID
        if not audience:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Admin Google OAuth not configured"
            )
    else:
        # For Flutter app: mobile sends token with aud=GOOGLE_CLIENT_ID;
        # Flutter web (Firebase Auth) sends token with aud=Firebase web client ID.
        # We try strict audience first, then fall back to no-audience check.
        audience = settings.GOOGLE_CLIENT_ID  # None is also accepted below
    
    # Verify Google token with the correct audience
    logger.info(f"Google login attempt: source={request.source}, audience={audience}")

    google_info = await verify_google_token(request.id_token, audience=audience)

    # Only skip audience check when GOOGLE_CLIENT_ID is not configured.
    # If it IS configured and verification fails, the token belongs to a different
    # app/project — do NOT retry unchecked (would accept tokens from any Google app).
    if not google_info and request.source != "admin" and not audience:
        logger.info("Retrying token verification without audience restriction (GOOGLE_CLIENT_ID not configured)")
        google_info = await verify_google_token(request.id_token, audience=None)

    # Flutter web can return a Firebase ID token instead of Google OAuth id_token.
    # Accept only Firebase tokens issued for Google sign-in to keep auth strict.
    if not google_info:
        firebase_claims = await anyio.to_thread.run_sync(
            verify_firebase_token, request.id_token
        )
        provider = (firebase_claims or {}).get("firebase", {}).get("sign_in_provider")
        if firebase_claims and provider == "google.com":
            logger.info("Accepted Firebase token for Google login flow")
            google_info = {
                "email": firebase_claims.get("email"),
                "email_verified": firebase_claims.get("email_verified", False),
                "name": firebase_claims.get("name"),
                "picture": firebase_claims.get("picture"),
            }

    if not google_info:
        logger.error(f"Google token verification returned None for source={request.source}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google ID token"
        )
    
    email = google_info.get("email")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email not provided by Google"
        )

    email_verified = google_info.get("email_verified") in (True, "true")

    if request.source == "admin" and not await find_user_by_email(db, email):
        if not (email_verified and settings.get_admin_role_for_email(email)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Email is not allowlisted for admin access."
            )

    # Account matching is the same rule as for every other social sign-in.
    claims = {
        "email": email,
        "email_verified": email_verified,
        "name": google_info.get("name"),
        "picture": google_info.get("picture"),
        "firebase": {"sign_in_provider": "google.com"},
    }
    try:
        user = await get_or_create_user_from_claims(db, claims)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if request.source == "admin":
        await db.refresh(user, ["role"])
        if user.role_level < 1 or not user.is_verified:
            await _audit_admin_login(db, http_request, "denied", user, via="google")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Admin privileges required."
            )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive"
        )

    # Update last login
    user.last_login = datetime.now(timezone.utc)
    if request.source == "admin":
        await _audit_admin_login(db, http_request, "ok", user, via="google")
    await db.commit()

    # Create tokens
    access_token, refresh_token = await issue_token_pair(db, user.id, user.hashed_password, method="google")
    if use_cookie:
        set_refresh_cookie(response, refresh_token, await refresh_lifetime_days(db, user.id))
        refresh_token = ""
    
    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user_id=str(user.id),
        username=user.username,
        email=user.email,
        role=user.role_slug if hasattr(user, 'role_slug') else "user",
    )


@router.post("/apple", response_model=LoginResponse)
async def apple_login(
    request: AppleLoginRequest,
    http_request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoginResponse:
    """Sign in or register with Apple (app only; admin sign-in stays Google)."""
    from app.core.apple_auth import AppleKeysUnavailable, AppleTokenError, verify_apple_identity_token
    from app.services.apple_sign_in import AppleSignInRefused, user_for_apple_claims

    client_ids = settings.apple_client_ids
    if not client_ids:
        raise refusal(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Sign in with Apple is not available.",
            {"reason": "apple_not_configured"},
        )
    try:
        claims = await verify_apple_identity_token(
            request.identity_token, raw_nonce=request.raw_nonce, client_ids=client_ids
        )
    except AppleKeysUnavailable:
        raise refusal(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Sign in with Apple is temporarily unavailable.",
            {"reason": "apple_keys_unavailable"},
        )
    except AppleTokenError as exc:
        logger.info("Apple identity token refused: %s", exc.reason)
        raise refusal(
            status.HTTP_401_UNAUTHORIZED, "Invalid Apple identity token", {"reason": "invalid_apple_token"}
        )

    name = " ".join(part.strip() for part in (request.given_name, request.family_name) if part and part.strip())
    try:
        result = await user_for_apple_claims(
            db, claims, display_name=name or None, request=http_request
        )
    except AppleSignInRefused as exc:
        if exc.reason == "apple_email_missing":
            raise refusal(
                status.HTTP_400_BAD_REQUEST,
                "Apple did not share an email address. Remove LexiLingo from your Apple ID's apps and try again.",
                {"reason": exc.reason},
            )
        if exc.reason == "admin_google_only":
            raise refusal(
                status.HTTP_409_CONFLICT,
                "Staff accounts sign in with Google only.",
                {"reason": exc.reason},
            )
        raise refusal(
            status.HTTP_409_CONFLICT,
            "An account with this email already exists. Sign in with your existing method.",
            {"reason": exc.reason},
        )
    user = result.user
    if result.linked_existing:
        background_tasks.add_task(
            EmailService.send_sign_in_linked_email,
            to_email=user.email,
            display_name=user.display_name,
            provider="Apple",
            lang=user.native_language,
        )

    if not user.is_active:
        raise refusal(status.HTTP_403_FORBIDDEN, "User account is inactive", {"reason": "account_inactive"})

    user.last_login = datetime.now(timezone.utc)
    await db.commit()
    access_token, refresh_token = await issue_token_pair(db, user.id, user.hashed_password, method="apple")
    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user_id=str(user.id),
        username=user.username,
        email=user.email,
        role=user.role_slug if hasattr(user, "role_slug") else "user",
    )


async def _facebook_claims(id_token: str) -> dict[str, Any]:
    """The claims of a genuine Facebook sign-in token that names an email."""
    from app.core.firebase_auth import verify_firebase_token

    claims = await anyio.to_thread.run_sync(verify_firebase_token, id_token)
    if not claims:
        logger.error("Firebase token verification failed for a Facebook token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Firebase ID token"
        )
    if (claims.get("firebase") or {}).get("sign_in_provider") != "facebook.com":
        logger.warning("Token provided is not a facebook.com login token.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not a Facebook sign-in token"
        )
    if not claims.get("email"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email not provided by Facebook/Firebase account."
        )
    return claims


@router.post("/facebook/link", response_model=MessageResponse)
async def link_facebook(
    request: FacebookLinkRequest,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    """
    Merge Facebook into the signed-in account.

    Both sides are proven: the session shows the caller owns the account, the token
    that they hold a Facebook account with the same email.
    """
    claims = await _facebook_claims(request.id_token)
    if normalize_email(claims["email"]) != normalize_email(current_user.email):
        raise refusal(
            status.HTTP_400_BAD_REQUEST,
            "This Facebook account uses a different email address.",
            {"reason": "email_mismatch"},
        )
    await lock_signed_in_user(db, current_user)
    if "facebook" not in (current_user.provider or []):
        current_user.add_provider("facebook")
        db.add(build_audit_log(
            actor_id=current_user.id, action="link_provider", resource_type="auth",
            resource_id=str(current_user.id), details={"provider": "facebook"}, request=http_request,
        ))
        await db.commit()
    return MessageResponse(message="Facebook is now linked to this account.")


@router.post("/facebook", response_model=LoginResponse)
async def facebook_login(
    request: FacebookLoginRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Login or register with Facebook via Firebase authentication.
    
    - Verifies Firebase ID token securely using Firebase Admin SDK
    - Uses same account linking / admin rules logic as Google
    - Returns JWT tokens
    """
    from app.core.firebase_auth import AccountLinkRequired, get_or_create_user_from_claims

    logger.info(f"Facebook (Firebase) login attempt: source={request.source}")

    claims = await _facebook_claims(request.id_token)

    try:
        user = await get_or_create_user_from_claims(db, claims)
    except AccountLinkRequired as exc:
        # 400, as before: installed apps read the sentence; newer ones read the reason.
        raise refusal(
            status.HTTP_400_BAD_REQUEST,
            str(exc),
            {"reason": "account_link_required", "methods": exc.methods},
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        )

    # For admin source verify the role (as done in Google logic)
    if request.source == "admin":
        # Admins sign in with Google only.
        await _audit_admin_login(db, http_request, "denied", user, via="facebook")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin sign-in uses Google."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive"
        )
    
    # Update last login
    user.last_login = datetime.now(timezone.utc)
    await db.commit()
    
    # Create tokens
    access_token, refresh_token = await issue_token_pair(db, user.id, user.hashed_password, method="facebook")
    
    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user_id=str(user.id),
        username=user.username,
        email=user.email,
        role=user.role_slug if hasattr(user, 'role_slug') else "user",
    )


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    request: ChangePasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Change password for authenticated user.
    
    Requires current password verification.
    """
    # By user id, not email: a stranger failing logins must not stop the owner changing the password.
    lockout_key = f"change-password:{current_user.id}"
    await login_lockout.ensure_not_locked(lockout_key)
    if not await verify_password_async(request.current_password, current_user.hashed_password):
        retry_after = await login_lockout.record_failure(lockout_key)
        if retry_after:
            raise login_lockout.locked_response(retry_after)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect"
        )
    
    await login_lockout.reset(lockout_key)

    # Check if user has local auth — OAuth-only accounts cannot change password
    if not current_user.has_local_auth:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot change password for OAuth accounts"
        )
    
    # Update password
    new_hash = await get_password_hash_async(request.new_password)
    await lock_signed_in_user(db, current_user)
    current_user.hashed_password = new_hash
    current_user.updated_at = datetime.now(timezone.utc)
    await _revoke_all_refresh_tokens(db, current_user.id)
    await db.commit()
    await SessionCut.publish(current_user.id)
    background_tasks.add_task(
        EmailService.send_password_changed_email,
        to_email=current_user.email,
        display_name=current_user.display_name,
        lang=current_user.native_language,
    )

    return MessageResponse(
        message="Password changed successfully",
        detail="Please login again with your new password."
    )


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    request: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Request password reset email.
    
    Generates a single-use reset token and confirms SMTP accepted the email.
    """
    from app.core.security import create_verification_token

    user = await find_user_by_email(db, request.email)
    
    # Product explicitly reports unknown accounts. Auth rate limiting still applies.
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account does not exist"
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")

    if not user.has_local_auth:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account uses social sign-in. Please sign in with Google or Facebook."
        )
    
    # Create reset token (1 hour expiry), bound to the current password hash so it works once.
    from app.core.security import password_fingerprint
    reset_token = create_verification_token(
        {"sub": str(user.id), "email": user.email, "purpose": "password_reset", "pfp": password_fingerprint(user.hashed_password)},
        expires_minutes=60
    )
    await release_read_transaction(db)

    sent = await EmailService.send_password_reset_email(
        to_email=user.email,
        reset_token=reset_token,
        display_name=user.display_name or user.username,
        lang=user.native_language,
    )
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to send reset email. Please try again later."
        )
    
    return MessageResponse(
        message="Password reset instructions have been sent.",
        detail="Check your email inbox."
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    request: ResetPasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Reset password using token from email.
    """
    from app.core.security import decode_verification_payload, password_fingerprint

    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid or expired reset token"
    )
    payload = decode_verification_payload(request.token, "password_reset")
    user_id = payload.get("sub") if payload else None
    if not user_id:
        raise invalid
    try:
        user_id = uuid.UUID(user_id)
    except (ValueError, TypeError, AttributeError):
        raise invalid
    
    # Find user
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update(key_share=True)
    )
    user = result.scalar_one_or_none()
    
    if not user or not user.is_active or not user.has_local_auth:
        raise invalid

    token_email = payload.get("email")
    if not isinstance(token_email, str) or normalize_email(token_email) != normalize_email(user.email):
        raise invalid
    
    # The token was issued for the password the account had then; once that changed (this
    # reset, or any other), the token is spent.
    if payload.get("pfp") != password_fingerprint(user.hashed_password):
        raise invalid

    # Opening the emailed link proves the inbox, so the account is verified. Without this
    # the next Google sign-in would treat the new password as unproven and drop it.
    if not user.is_verified:
        from app.core.firebase_auth import drop_unproven_credentials
        await drop_unproven_credentials(db, user)
        user.is_verified = True

    # Update password
    user.hashed_password = await get_password_hash_async(request.new_password)
    user.updated_at = datetime.now(timezone.utc)
    await _revoke_all_refresh_tokens(db, user.id)
    await db.commit()
    await SessionCut.publish(user.id)
    background_tasks.add_task(
        EmailService.send_password_changed_email,
        to_email=user.email,
        display_name=user.display_name,
        lang=user.native_language,
    )

    return MessageResponse(
        message="Password reset successfully",
        detail="You can now login with your new password."
    )


@router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email(
    request: VerifyEmailRequest,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(None),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Verify email using token.

    The link proves the inbox, not who registered. Someone may have signed up with another
    person's address, so their password and sessions survive only when this request also shows
    it comes from them: their own session, or that password.
    """
    from app.core.security import decode_verification_payload
    
    # Verify token
    payload = decode_verification_payload(request.token, "email_verify")
    user_id = payload.get("sub") if payload else None
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token"
        )
    try:
        user_id = uuid.UUID(user_id)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    
    # Find user
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update(key_share=True)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is inactive")

    token_email = payload.get("email")
    if not isinstance(token_email, str) or normalize_email(token_email) != normalize_email(user.email):
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    
    if user.is_verified:
        return VerifyEmailResponse(
            verified=True,
            message="Email already verified"
        )
    
    if request.new_password is not None or not await is_registrant(
        user, authorization=authorization, password=request.password
    ):
        if request.new_password is None and (request.ask_password or request.password is not None):
            return VerifyEmailResponse(
                verified=False,
                needs_password=True,
                has_password=user.has_local_auth,
                message="Confirm the password for this account",
            )
        await replace_unproven_credentials(db, user, request.new_password)
        sessions_cut = True
    else:
        sessions_cut = False

    user.is_verified = True
    user.updated_at = datetime.now(timezone.utc)
    await db.commit()
    if sessions_cut:
        await SessionCut.publish(user.id)
    background_tasks.add_task(
        EmailService.send_welcome_email,
        to_email=user.email,
        display_name=user.display_name,
        lang=user.native_language,
    )

    if not request.issue_session:
        return VerifyEmailResponse(verified=True, message="Email verified successfully")

    # Opening the link is proof of the inbox, the same proof a password reset relies on, so it
    # signs the learner in instead of sending them back to a login form. Only on this first
    # transition: the "already verified" branch above returns no session, so a link is a
    # one-time login.
    user_id = str(user.id)
    access_token, refresh_token = await issue_token_pair(db, user.id, user.hashed_password, method="email_link")

    return VerifyEmailResponse(
        verified=True,
        message="Email verified successfully",
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user_id=user_id,
        username=user.username,
        email=user.email,
        role=user.role_slug if hasattr(user, "role_slug") else "user",
    )


# ============================================================================
# Admin password login
# ============================================================================

def _require_admin_code_login() -> None:
    if not settings.ADMIN_CODE_LOGIN_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


@router.post("/admin/login", dependencies=[Depends(_require_admin_code_login)])
async def admin_login(
    body: dict,
    http_request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Login to the admin panel with email + password.
    Only users with role_level >= 1 (admin/super_admin) are accepted.
    """
    email: str = (body.get("email") or "").strip().lower()
    password: str = body.get("password") or ""

    if not email or not password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email and password are required")

    await login_lockout.ensure_not_locked(email)

    user = await find_user_by_email(db, email)

    hash_to_check = user.hashed_password if (user and user.hashed_password) else _DUMMY_HASH
    password_ok = await verify_password_async(password, hash_to_check)

    if not user or not password_ok:
        await _audit_admin_login(db, http_request, "failed", None, email=email)
        retry_after = await login_lockout.record_failure(email)
        if retry_after:
            raise login_lockout.locked_response(retry_after)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    await login_lockout.reset(email)

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please check your inbox for a verification link before logging in.",
        )

    if getattr(user, "role_level", 0) < 1:
        await _audit_admin_login(db, http_request, "denied", user)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")

    user.last_login = datetime.now(timezone.utc)
    record_admin_action(
        db, user, "login", "auth", user.id, {"email": user.email, "via": "password"}, http_request
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()

    access_token, refresh_token_val = await issue_token_pair(db, user.id, user.hashed_password, method="password")

    user_data = _build_user_response(user)

    return {
        "success": True,
        "message": "Login successful",
        "data": {
            "access_token": access_token,
            "refresh_token": refresh_token_val,
            "token_type": "bearer",
            "user": user_data.model_dump(),
        },
    }


# ============================================================================
# Admin passwordless OTP login (kept for backward compatibility)
# ============================================================================

# Dev/test fallback store: {email: (otp, expires_at)}. Production requires Redis.
_admin_otp_store: dict[str, tuple[str, float]] = {}
_OTP_TTL_SECONDS = 300  # 5 minutes
_ADMIN_OTP_KEY_PREFIX = "admin:otp:"
_ADMIN_OTP_ATTEMPT_PREFIX = "admin:otp-attempts:"
_ADMIN_OTP_COOLDOWN_PREFIX = "admin:otp-cooldown:"
_ADMIN_OTP_MAX_ATTEMPTS = 5
_ADMIN_OTP_COOLDOWN_SECONDS = 60
_admin_otp_attempts: dict[str, tuple[int, float]] = {}
_admin_otp_cooldowns: dict[str, float] = {}
_admin_otp_locks: dict[str, asyncio.Lock] = {}


async def _get_admin_otp_redis():
    redis = await RedisClient.get_instance()
    if redis is None and settings.is_production:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin OTP storage is unavailable",
        )
    return redis


async def _store_admin_otp(email: str, otp: str, redis=None) -> None:
    redis = redis if redis is not None else await _get_admin_otp_redis()
    if redis is not None:
        await redis.setex(f"{_ADMIN_OTP_KEY_PREFIX}{email}", _OTP_TTL_SECONDS, otp)
        return
    _admin_otp_store[email] = (otp, time.time() + _OTP_TTL_SECONDS)


async def _claim_admin_otp_cooldown(email: str, redis=None) -> bool:
    redis = redis if redis is not None else await _get_admin_otp_redis()
    if redis is not None:
        claimed = await redis.set(
            f"{_ADMIN_OTP_COOLDOWN_PREFIX}{email}", "1",
            ex=_ADMIN_OTP_COOLDOWN_SECONDS, nx=True,
        )
        return bool(claimed)
    now = time.time()
    if _admin_otp_cooldowns.get(email, 0) > now:
        return False
    _admin_otp_cooldowns[email] = now + _ADMIN_OTP_COOLDOWN_SECONDS
    return True


async def _record_admin_otp_failure(email: str, redis=None) -> None:
    redis = redis if redis is not None else await _get_admin_otp_redis()
    if redis is not None:
        key = f"{_ADMIN_OTP_ATTEMPT_PREFIX}{email}"
        count = await redis.incr(key)
        if int(count) == 1:
            await redis.expire(key, _OTP_TTL_SECONDS)
        return
    count, expires_at = _admin_otp_attempts.get(email, (0, 0))
    now = time.time()
    _admin_otp_attempts[email] = (
        (count if expires_at > now else 0) + 1,
        expires_at if expires_at > now else now + _OTP_TTL_SECONDS,
    )


async def _admin_otp_attempts_exhausted(email: str, redis=None) -> bool:
    redis = redis if redis is not None else await _get_admin_otp_redis()
    if redis is not None:
        value = await redis.get(f"{_ADMIN_OTP_ATTEMPT_PREFIX}{email}")
        return int(value or 0) >= _ADMIN_OTP_MAX_ATTEMPTS
    count, expires_at = _admin_otp_attempts.get(email, (0, 0))
    return expires_at > time.time() and count >= _ADMIN_OTP_MAX_ATTEMPTS


async def _consume_admin_otp(email: str, otp: str, redis=None) -> bool:
    redis = redis if redis is not None else await _get_admin_otp_redis()
    if redis is not None:
        result = int(await redis.eval(
            """
            local attempts = tonumber(redis.call("GET", KEYS[2]) or "0")
            if attempts >= tonumber(ARGV[2]) then
                return -1
            end
            if redis.call("GET", KEYS[1]) == ARGV[1] then
                redis.call("DEL", KEYS[1])
                redis.call("DEL", KEYS[2])
                return 1
            end
            attempts = redis.call("INCR", KEYS[2])
            if attempts == 1 then
                redis.call("EXPIRE", KEYS[2], ARGV[3])
            end
            return 0
            """,
            2,
            f"{_ADMIN_OTP_KEY_PREFIX}{email}",
            f"{_ADMIN_OTP_ATTEMPT_PREFIX}{email}",
            otp,
            _ADMIN_OTP_MAX_ATTEMPTS,
            _OTP_TTL_SECONDS,
        ))
        return result == 1

    lock = _admin_otp_locks.setdefault(email, asyncio.Lock())
    async with lock:
        if await _admin_otp_attempts_exhausted(email, redis):
            return False
        stored = _admin_otp_store.get(email)
        if not stored or stored[1] < time.time() or stored[0] != otp:
            await _record_admin_otp_failure(email, redis)
            return False
        del _admin_otp_store[email]
        _admin_otp_attempts.pop(email, None)
        return True


@router.post("/admin/request-otp", dependencies=[Depends(_require_admin_code_login)])
async def admin_request_otp(
    body: dict,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Send a 6-digit OTP to an admin email address.
    Only users with role_level >= 1 (admin/super_admin) are accepted.
    """
    email: str = (body.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email is required")
    otp_redis = await _get_admin_otp_redis()
    if not await _claim_admin_otp_cooldown(email, otp_redis):
        return {"success": True, "message": "If this email belongs to an admin, an OTP has been sent."}

    user = await find_user_by_email(db, email)

    # Respond the same way whether the user exists or not (anti-enumeration)
    if user and user.is_active and user.is_verified and getattr(user, "role_level", 0) >= 1:
        otp = f"{secrets.randbelow(1_000_000):06d}"
        await _store_admin_otp(email, otp, otp_redis)

        try:
            from app.services.email_service import EmailService
            await run_in_threadpool(
                EmailService._send_message_blocking,
                EmailService._build_otp_message(
                    to_email=user.email,
                    otp=otp,
                    display_name=user.display_name or user.username or email,
                ),
            )
        except Exception as exc:
            logger.warning("Failed to send admin OTP to user %s: %s", user.id, type(exc).__name__)

    return {"success": True, "message": "If this email belongs to an admin, an OTP has been sent."}


@router.post("/admin/verify-otp", dependencies=[Depends(_require_admin_code_login)])
async def admin_verify_otp(
    body: dict,
    http_request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Verify the 6-digit OTP and return JWT tokens for admin access.
    """
    email: str = (body.get("email") or "").strip().lower()
    otp: str = (body.get("otp") or "").strip()

    if not email or not otp:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email and OTP are required")

    if not await _consume_admin_otp(email, otp):
        await _audit_admin_login(db, http_request, "failed", None, email=email, via="otp")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OTP")

    user = await find_user_by_email(db, email)

    if not user or not user.is_active or not user.is_verified or getattr(user, "role_level", 0) < 1:
        await _audit_admin_login(db, http_request, "denied", user, email=email, via="otp")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    user.last_login = datetime.now(timezone.utc)
    await _audit_admin_login(db, http_request, "ok", user, via="otp")

    access_token, refresh_token_val = await issue_token_pair(db, user.id, user.hashed_password, method="otp")

    user_data = _build_user_response(user)

    return {
        "success": True,
        "message": "Login successful",
        "data": {
            "access_token": access_token,
            "refresh_token": refresh_token_val,
            "token_type": "bearer",
            "user": user_data.model_dump(),
        },
    }
