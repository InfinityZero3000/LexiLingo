"""Referral system endpoints."""

from __future__ import annotations

import secrets
import string
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, get_current_verified_user
from app.core.email_identity import canonical_email
from app.crud.gamification import WalletCRUD
from app.models.gamification import WalletTransaction
from app.models.user import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/referral", tags=["Referral"])

_REFERRAL_REWARD_GEMS = 50
# A referral rewards bringing someone new. Without a window, two established
# accounts could each claim the other's code for 100 gems apiece.
_CLAIM_WINDOW = timedelta(days=7)
# Each new account needs a verified email, but plus-addressing and Gmail dots make
# those free (a+1@gmail.com, a.b@gmail.com…). canonical_email catches the referrer's
# own inbox and repeats of one inbox; this cap bounds farming with distinct inboxes.
# Past it the claimer still gets their welcome bonus and the link is still recorded;
# only the referrer stops being paid.
_MAX_REWARDED_REFERRALS_PER_DAY = 10
_REFERRER_REWARD_SOURCE = "referral_reward"
_ALPHABET = string.ascii_uppercase + string.digits


def _generate_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


def referral_link(code: str) -> str:
    """The web app and the app links (Android, iOS) both route /referral/<code>."""
    return f"{settings.APP_PUBLIC_URL.rstrip('/')}/referral/{code}"


async def _inbox_already_referred(db: AsyncSession, user: User) -> bool:
    """Has another account on this user's inbox (canonical_email) already claimed a referral?

    An inbox brings one new learner; its plus-tags and Gmail dots are the same person.
    SQL narrows by domain and first letter, canonical_email decides.
    """
    inbox = canonical_email(user.email)
    if db.get_bind().dialect.name == "postgresql":
        # Two accounts on one inbox claiming different referrers lock different
        # rows; this serialises them so the second sees the first.
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"referral_inbox:{inbox}"},
        )
    local, _, domain = inbox.rpartition("@")
    lowered = func.lower(User.email)
    if local:
        domains = ["gmail.com", "googlemail.com"] if domain == "gmail.com" else [domain]
        narrow = and_(
            lowered.startswith(local[:1], autoescape=True),
            or_(*(lowered.endswith(f"@{d}", autoescape=True) for d in domains)),
        )
    else:
        narrow = lowered == inbox
    emails = (
        await db.execute(
            select(User.email).where(
                User.referred_by.is_not(None), User.id != user.id, narrow
            )
        )
    ).scalars().all()
    return any(canonical_email(email) == inbox for email in emails)


class ReferralInfoResponse(BaseModel):
    referral_code: str
    referral_link: str
    referred_by: UUID | None
    total_referrals: int


class ClaimResponse(BaseModel):
    message: str
    gems_awarded: int


@router.get("/my-code", response_model=ReferralInfoResponse)
async def get_my_referral_code(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferralInfoResponse:
    """Get or generate a referral code for the current user."""
    if not current_user.referral_code:
        for _ in range(10):
            code = _generate_code()
            existing = (
                await db.execute(select(User).where(User.referral_code == code))
            ).scalar_one_or_none()
            if not existing:
                current_user.referral_code = code
                await db.commit()
                break
        else:
            raise HTTPException(status_code=500, detail="Could not generate unique code")

    count: int = (
        await db.execute(
            select(func.count()).select_from(User).where(User.referred_by == current_user.id)
        )
    ).scalar_one()

    return ReferralInfoResponse(
        referral_code=current_user.referral_code,
        referral_link=referral_link(current_user.referral_code),
        referred_by=current_user.referred_by,
        total_referrals=count,
    )


@router.post("/claim/{code}", response_model=ClaimResponse)
async def claim_referral_code(
    code: str = Path(..., min_length=6, max_length=12),
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ClaimResponse:
    """Claim a referral code. Can only be used once, and not on your own code."""
    # Re-fetch current user with a row-level lock to prevent concurrent double-claims.
    locked_user = (
        await db.execute(
            select(User).where(User.id == current_user.id).with_for_update()
            # Auth already loaded this row; without a refresh a concurrent claim's
            # referred_by stays invisible and the same learner is paid twice.
            .execution_options(populate_existing=True)
        )
    ).scalar_one()

    if locked_user.referred_by is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already used a referral code.",
        )

    # Locked too: the daily cap below is counted before the referrer's wallet is
    # touched, so two claims of one code at once both saw room for one more.
    referrer = (
        await db.execute(
            select(User).where(User.referral_code == code.upper()).with_for_update()
        )
    ).scalar_one_or_none()

    if not referrer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid referral code.",
        )
    claimer_inbox = canonical_email(locked_user.email)
    if referrer.id == locked_user.id or canonical_email(referrer.email) == claimer_inbox:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot use your own referral code.",
        )
    if referrer.referred_by == locked_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot use the code of someone you referred.",
        )
    created_at = locked_user.created_at
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if created_at is not None and now - created_at > _CLAIM_WINDOW:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Referral codes can only be used within 7 days of signing up.",
        )

    # WalletCRUD.add_gems locks the wallet row, creates a missing wallet and
    # bumps total_gems_earned. The inline `wallet.gems += …` this replaced did
    # none of that: concurrent claims on one referrer lost updates, and a user
    # with no wallet row was told "you both received 50 gems" and got nothing.
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rewarded_today = (
        await db.execute(
            select(func.count(WalletTransaction.id)).where(
                WalletTransaction.user_id == referrer.id,
                WalletTransaction.source == _REFERRER_REWARD_SOURCE,
                WalletTransaction.created_at >= day_start,
            )
        )
    ).scalar() or 0
    repeat_inbox = await _inbox_already_referred(db, locked_user)
    if repeat_inbox:
        logger.warning(
            "Inbox of %s was already referred; claim recorded, nobody paid", locked_user.id
        )
    elif rewarded_today < _MAX_REWARDED_REFERRALS_PER_DAY:
        await WalletCRUD.add_gems(
            db,
            referrer.id,
            _REFERRAL_REWARD_GEMS,
            source=_REFERRER_REWARD_SOURCE,
            description="Referral reward for inviting a friend",
            commit=False,
        )
    else:
        logger.warning(
            "Referrer %s hit the daily referral reward cap; not paid for %s",
            referrer.id, locked_user.id,
        )

    gems_awarded = 0
    if not repeat_inbox:
        await WalletCRUD.add_gems(
            db,
            locked_user.id,
            _REFERRAL_REWARD_GEMS,
            source="referral_bonus",
            description=f"Welcome bonus for using referral code {code.upper()}",
            commit=False,
        )
        gems_awarded = _REFERRAL_REWARD_GEMS

    locked_user.referred_by = referrer.id
    await db.commit()
    logger.info("Referral claimed: %s referred %s", referrer.id, locked_user.id)

    return ClaimResponse(
        message=(
            f"Referral code applied! You both received {_REFERRAL_REWARD_GEMS} gems."
            if gems_awarded
            else "Referral code applied. This email was already welcomed, so no gems this time."
        ),
        gems_awarded=gems_awarded,
    )
