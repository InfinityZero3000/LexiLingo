"""Which account a verified Apple identity opens."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.apple_auth import claim_is_true
from app.core.firebase_auth import get_or_create_user_from_claims
from app.models.user import User, UserAuthIdentity
from app.services.user_lookup import find_user_by_email, normalize_email

APPLE = "apple"
RELAY_DOMAIN = "@privaterelay.appleid.com"


class AppleSignInRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def _linked_user(db: AsyncSession, subject: str) -> User | None:
    user_id = await db.scalar(
        select(UserAuthIdentity.user_id).where(
            UserAuthIdentity.provider == APPLE, UserAuthIdentity.subject == subject
        )
    )
    return await db.get(User, user_id) if user_id is not None else None


def is_relay_email(email: str, claims: dict[str, Any]) -> bool:
    return claim_is_true(claims.get("is_private_email")) or email.lower().endswith(RELAY_DOMAIN)


async def user_for_apple_claims(
    db: AsyncSession, claims: dict[str, Any], *, display_name: str | None = None
) -> User:
    """The account linked to this Apple `sub`; on first sign-in, link or create one.

    Apple sends the email only at the first sign-in, so `sub` is the key from then on. An
    existing account is joined only when Apple verified the email and it is a real address:
    a relay address belongs to this Apple ID alone and never opens someone else's account.
    """
    subject = claims["sub"]
    user = await _linked_user(db, subject)
    if user is not None:
        return user

    email = claims.get("email")
    if not isinstance(email, str) or not email.strip():
        raise AppleSignInRefused("apple_email_missing")
    verified = claim_is_true(claims.get("email_verified"))
    existing = await find_user_by_email(db, email)
    if existing is not None and (not verified or is_relay_email(email, claims)):
        raise AppleSignInRefused("account_exists")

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
    try:
        await db.commit()
    except IntegrityError:
        # A concurrent first sign-in with the same Apple ID linked it first.
        await db.rollback()
        linked = await _linked_user(db, subject)
        if linked is None:
            raise
        return linked
    return user
