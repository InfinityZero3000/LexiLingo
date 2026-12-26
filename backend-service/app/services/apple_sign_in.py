"""Which account a verified Apple identity opens, and removing that link."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.apple_auth import claim_is_true
from app.core.firebase_auth import get_or_create_user_from_claims
from app.models.user import User, UserAuthIdentity
from app.services.admin_audit import build_audit_log
from app.services.user_lookup import find_user_by_email, normalize_email

APPLE = "apple"
RELAY_DOMAIN = "@privaterelay.appleid.com"
# Ways back into an account other than Apple: a password, or a Google/Facebook sign-in.
OTHER_SIGN_IN_METHODS = ("local", "google", "facebook")


class AppleSignInRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class AppleSignIn:
    user: User
    # True when Apple was just linked to an account that already existed: its owner is told.
    linked_existing: bool = False


async def _linked_user(db: AsyncSession, subject: str) -> User | None:
    user_id = await db.scalar(
        select(UserAuthIdentity.user_id).where(
            UserAuthIdentity.provider == APPLE, UserAuthIdentity.subject == subject
        )
    )
    return await db.get(User, user_id, populate_existing=True) if user_id is not None else None


def is_relay_email(email: str, claims: dict[str, Any]) -> bool:
    return claim_is_true(claims.get("is_private_email")) or email.lower().endswith(RELAY_DOMAIN)


async def user_for_apple_claims(
    db: AsyncSession,
    claims: dict[str, Any],
    *,
    display_name: str | None = None,
    request: Request | None = None,
    _retried: bool = False,
) -> AppleSignIn:
    """The account linked to this Apple `sub`; on first sign-in, link or create one.

    Apple sends the email only at the first sign-in, so `sub` is the key from then on. An
    existing account is joined only when Apple verified the email and it is a real address:
    a relay address belongs to this Apple ID alone and never opens someone else's account.
    Staff accounts sign in with Google only, so Apple is never linked to one.
    """
    subject = claims["sub"]
    user = await _linked_user(db, subject)
    if user is not None:
        return AppleSignIn(user)

    email = claims.get("email")
    if not isinstance(email, str) or not email.strip():
        raise AppleSignInRefused("apple_email_missing")
    verified = claim_is_true(claims.get("email_verified"))
    existing = await find_user_by_email(db, email)
    if existing is not None:
        if not verified or is_relay_email(email, claims):
            raise AppleSignInRefused("account_exists")
        if existing.role_level >= 1:
            raise AppleSignInRefused("admin_google_only")

    try:
        user = await get_or_create_user_from_claims(
            db,
            {
                "email": email,
                "email_verified": verified,
                "name": (display_name or "").strip() or email.split("@", 1)[0],
                "sub": subject,
            },
            provider_tag=APPLE,
        )
        db.add(UserAuthIdentity(
            user_id=user.id, provider=APPLE, subject=subject, email_at_link=normalize_email(email)
        ))
        if existing is not None:
            db.add(build_audit_log(
                actor_id=user.id, action="link_provider", resource_type="auth",
                resource_id=str(user.id), details={"provider": APPLE}, request=request,
            ))
        await db.commit()
    except IntegrityError:
        # A concurrent first sign-in with the same Apple ID created the account or the link first.
        await db.rollback()
        linked = await _linked_user(db, subject)
        if linked is not None:
            return AppleSignIn(linked)
        if _retried:
            raise
        return await user_for_apple_claims(
            db, claims, display_name=display_name, request=request, _retried=True
        )
    return AppleSignIn(user, linked_existing=existing is not None)


async def unlink_apple(db: AsyncSession, user: User, *, request: Request | None = None) -> None:
    """Remove the Apple link, only while the account keeps another way in."""
    linked = await db.scalar(
        select(UserAuthIdentity.id).where(
            UserAuthIdentity.user_id == user.id, UserAuthIdentity.provider == APPLE
        )
    )
    if linked is None and APPLE not in (user.provider or []):
        raise AppleSignInRefused("not_linked")
    if not any(method in (user.provider or []) for method in OTHER_SIGN_IN_METHODS):
        raise AppleSignInRefused("last_sign_in_method")
    await db.execute(
        delete(UserAuthIdentity).where(
            UserAuthIdentity.user_id == user.id, UserAuthIdentity.provider == APPLE
        )
    )
    user.provider = [p for p in (user.provider or []) if p != APPLE]
    db.add(build_audit_log(
        actor_id=user.id, action="unlink_provider", resource_type="auth",
        resource_id=str(user.id), details={"provider": APPLE}, request=request,
    ))
    await db.commit()
