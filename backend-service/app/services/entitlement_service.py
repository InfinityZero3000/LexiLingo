"""Server-authoritative entitlement state: the one place that decides "is this user premium now".

Every reader goes through `EntitlementService.is_active` (or `view` / `row_is_active`);
every writer (RevenueCat sync, RevenueCat webhook, admin grant/revoke) goes through a
method here. `tests/test_architecture_guards.py` fails when another module uses
`UserEntitlement` or compares an entitlement's status/expiry itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entitlement import RevenueCatWebhookEvent, UserEntitlement
from app.services.revenuecat_client import RevenueCatClient, RevenueCatUnavailableError

PREMIUM = "premium"
ACTIVE = "active"
EXPIRED = "expired"
REVOKED = "revoked"
SOURCE_REVENUECAT = "revenuecat"
SOURCE_ADMIN = "admin"
WEBHOOK_EVENT_RETENTION_DAYS = 90


class PaidSubscriptionActive(Exception):
    """An admin grant would overwrite a paid subscription that is still running."""


@dataclass(frozen=True)
class EntitlementView:
    row: UserEntitlement | None
    active: bool


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _now(now: datetime | None) -> datetime:
    return _aware(now) if now else datetime.now(UTC)


class EntitlementService:
    """RevenueCat is the source of truth for paid grants. On a RevenueCat outage sync fails
    closed on new grants and keeps already-confirmed ones until they expire."""

    @staticmethod
    def row_is_active(row: UserEntitlement | None, now: datetime | None = None) -> bool:
        """Active status and not past `expires_at` (None = lifetime). Revoked/expired never."""
        if row is None or row.status != ACTIVE:
            return False
        return row.expires_at is None or _aware(row.expires_at) > _now(now)

    @staticmethod
    async def get(db: AsyncSession, user_id: UUID, entitlement_id: str = PREMIUM) -> UserEntitlement | None:
        result = await db.execute(
            select(UserEntitlement).where(
                UserEntitlement.user_id == user_id,
                UserEntitlement.entitlement_id == entitlement_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def view(
        db: AsyncSession, user_id: UUID, entitlement_id: str = PREMIUM, *, now: datetime | None = None
    ) -> EntitlementView:
        """The stored row (for display) and whether it is active now."""
        row = await EntitlementService.get(db, user_id, entitlement_id)
        active = settings.PREMIUM_FORCE_ENABLED or EntitlementService.row_is_active(row, now)
        return EntitlementView(row=row, active=active)

    @staticmethod
    async def is_active(
        db: AsyncSession, user_id: UUID, entitlement_id: str = PREMIUM, *, now: datetime | None = None
    ) -> bool:
        if settings.PREMIUM_FORCE_ENABLED:
            return True
        row = await EntitlementService.get(db, user_id, entitlement_id)
        return EntitlementService.row_is_active(row, now)

    @staticmethod
    async def sync(
        db: AsyncSession,
        user_id: UUID,
        entitlement_id: str = PREMIUM,
        *,
        client: RevenueCatClient | None = None,
    ) -> tuple[UserEntitlement | None, bool]:
        """Fetch the subscriber's current entitlements from RevenueCat and
        upsert the local row. Returns `(row, degraded)` — `row` is the
        existing row (possibly stale) when `degraded` is True."""
        rc = client or RevenueCatClient()
        try:
            entitlements = await rc.get_subscriber_entitlements(str(user_id))
        except RevenueCatUnavailableError:
            existing = await EntitlementService.get(db, user_id, entitlement_id)
            return existing, True

        grant = entitlements.get(entitlement_id)
        row = await EntitlementService.get(db, user_id, entitlement_id)
        now = datetime.now(UTC)

        if grant is None:
            status = "none"
            product_id = None
            expires_at = None
        else:
            expires_raw = grant.get("expires_date")
            expires_at = (
                datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
                if expires_raw
                else None
            )
            status = ACTIVE if expires_at is None or expires_at > now else EXPIRED
            product_id = grant.get("product_identifier")

        # A premium an admin granted is not in RevenueCat, so "no grant there" must not
        # erase it before it runs out; a real paid grant (status == "active") still wins.
        if (
            row is not None
            and row.source == SOURCE_ADMIN
            and status != ACTIVE
            and EntitlementService.row_is_active(row, now)
        ):
            return row, False

        if row is None:
            row = UserEntitlement(user_id=user_id, entitlement_id=entitlement_id, source=SOURCE_REVENUECAT)
            db.add(row)
        row.product_id = product_id
        row.status = status
        row.expires_at = expires_at
        row.source = SOURCE_REVENUECAT

        await db.commit()
        await db.refresh(row)
        return row, False

    @staticmethod
    async def apply_store_event(
        db: AsyncSession,
        user_id: UUID,
        entitlement_id: str,
        *,
        status: str,
        expires_at: datetime | None,
        product_id: str | None,
        event_at: datetime | None,
        now: datetime | None = None,
    ) -> str:
        """Write what a RevenueCat webhook event says. Does not commit; the caller holds the
        user lock. Returns `applied`, `stale` (older than the event already applied) or
        `kept_admin` (an inactive store state must not end a running admin grant)."""
        now = _now(now)
        row = await EntitlementService.get(db, user_id, entitlement_id)
        if (
            row is not None
            and event_at is not None
            and row.last_event_at is not None
            and _aware(row.last_event_at) > event_at
        ):
            return "stale"
        if (
            row is not None
            and row.source == SOURCE_ADMIN
            and status != ACTIVE
            and EntitlementService.row_is_active(row, now)
        ):
            return "kept_admin"
        if row is None:
            row = UserEntitlement(user_id=user_id, entitlement_id=entitlement_id, source=SOURCE_REVENUECAT)
            db.add(row)
        row.status = status
        row.expires_at = expires_at
        if product_id is not None:
            row.product_id = product_id
        row.source = SOURCE_REVENUECAT
        row.last_event_at = event_at or now
        row.synced_at = now
        return "applied"

    @staticmethod
    async def admin_grant(
        db: AsyncSession, user_id: UUID, days: int, *, now: datetime | None = None
    ) -> UserEntitlement:
        """Premium for `days`, never over a paid subscription that is still running. No commit."""
        now = _now(now)
        row = await EntitlementService.get(db, user_id, PREMIUM)
        if row is not None and row.source != SOURCE_ADMIN and EntitlementService.row_is_active(row, now):
            raise PaidSubscriptionActive()
        if row is None:
            row = UserEntitlement(user_id=user_id, entitlement_id=PREMIUM, status=ACTIVE)
            db.add(row)
        row.status = ACTIVE
        row.expires_at = now + timedelta(days=days)
        row.source = SOURCE_ADMIN
        row.product_id = "admin_grant"
        row.synced_at = now
        return row

    @staticmethod
    async def admin_revoke(
        db: AsyncSession, user_id: UUID, *, now: datetime | None = None
    ) -> UserEntitlement | None:
        """End an admin grant now. None when the row is not an admin grant. No commit."""
        now = _now(now)
        row = await EntitlementService.get(db, user_id, PREMIUM)
        if row is None or row.source != SOURCE_ADMIN:
            return None
        row.status = EXPIRED
        row.expires_at = now
        row.synced_at = now
        return row

    @staticmethod
    async def prune_webhook_events(
        db: AsyncSession, *, now: datetime | None = None, retention_days: int = WEBHOOK_EVENT_RETENTION_DAYS
    ) -> int:
        cutoff = _now(now) - timedelta(days=retention_days)
        result = await db.execute(
            delete(RevenueCatWebhookEvent).where(RevenueCatWebhookEvent.received_at < cutoff)
        )
        await db.commit()
        return int(result.rowcount or 0)
