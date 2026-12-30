"""Entitlement API routes.

Server-authoritative premium state. The Flutter client's local RevenueCat
SDK state is a UX hint only; premium-gated routes use `require_premium`,
which reads `EntitlementService.is_active`.
"""

import secrets

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.refusal import refusal
from app.models.user import User
from app.schemas.entitlements import EntitlementStatus
from app.services.entitlement_service import EntitlementService
from app.services.revenuecat_webhook import handle_revenuecat_event

router = APIRouter(prefix="/entitlements", tags=["Entitlements"])


def _to_status(row, entitlement_id: str, degraded: bool) -> EntitlementStatus:
    if settings.PREMIUM_FORCE_ENABLED:
        return EntitlementStatus(entitlement_id=entitlement_id, active=True, source="dev_override")
    if row is None:
        return EntitlementStatus(
            entitlement_id=entitlement_id,
            active=False,
            source="revenuecat",
            degraded=degraded,
        )
    return EntitlementStatus(
        entitlement_id=row.entitlement_id,
        active=EntitlementService.row_is_active(row),
        product_id=row.product_id,
        expires_at=row.expires_at,
        source=row.source,
        synced_at=row.synced_at,
        degraded=degraded,
    )


@router.post("/sync", response_model=EntitlementStatus)
async def sync_entitlement(
    entitlement_id: str = "premium",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> EntitlementStatus:
    """Re-fetch this user's entitlement state from RevenueCat.

    Call right after a purchase/restore completes, and once per app-start
    session. Ignores any client-submitted purchase payload — verification
    is entirely server-to-RevenueCat.
    """
    if settings.PREMIUM_FORCE_ENABLED:
        return _to_status(None, entitlement_id, False)
    row, degraded = await EntitlementService.sync(db, current_user.id, entitlement_id)
    return _to_status(row, entitlement_id, degraded)


@router.get("/me", response_model=EntitlementStatus)
async def get_my_entitlement(
    entitlement_id: str = "premium",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> EntitlementStatus:
    """Read the cached entitlement state. Does not call RevenueCat."""
    view = await EntitlementService.view(db, current_user.id, entitlement_id)
    return _to_status(view.row, entitlement_id, degraded=False)


def _webhook_authorized(header: str, secret: str) -> bool:
    candidates = (secret, f"Bearer {secret}")
    return bool(header) and any(
        secrets.compare_digest(header.encode(), c.encode()) for c in candidates
    )


@router.post("/revenuecat/webhook")
async def revenuecat_webhook(
    request: Request,
    authorization: str = Header(default=""),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """RevenueCat server-to-server events (renewal, cancellation, expiry, refund...).

    Authenticated by the Authorization header value configured on the RevenueCat
    webhook; with no `REVENUECAT_WEBHOOK_SECRET` set every call is refused.
    """
    secret = (settings.REVENUECAT_WEBHOOK_SECRET or "").strip()
    if not secret:
        raise refusal(503, "RevenueCat webhook is not configured", {"reason": "revenuecat_not_configured"})
    if not _webhook_authorized(authorization, secret):
        raise refusal(401, "Invalid webhook authorization", {"reason": "invalid_webhook_authorization"})
    try:
        payload = await request.json()
    except (ValueError, RecursionError):
        raise refusal(400, "Body is not JSON", {"reason": "invalid_revenuecat_event"})
    return await handle_revenuecat_event(db, payload)
