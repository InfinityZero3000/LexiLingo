"""RevenueCat webhook events -> entitlement writes, once per event id.

RevenueCat delivers at least once and retries on any non-2xx, so every event we can
read is answered 200 and recorded: a replay finds the id and does nothing, an unknown
user or type is recorded as such instead of being retried for days. The app logs in to
RevenueCat with our user id (`PurchasesService.identifyUser`), so `app_user_id` (or one
of its aliases) is a `users.id`. All entitlement writes go through `EntitlementService`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db_locks import lock_users
from app.core.refusal import refusal
from app.models.entitlement import RevenueCatWebhookEvent
from app.models.user import User
from app.services.entitlement_service import (
    ACTIVE,
    EXPIRED,
    PREMIUM,
    REVOKED,
    EntitlementService,
)

logger = logging.getLogger(__name__)

GRANT_TYPES = frozenset({
    "INITIAL_PURCHASE",
    "RENEWAL",
    "PRODUCT_CHANGE",
    "UNCANCELLATION",
    "NON_RENEWING_PURCHASE",
    "SUBSCRIPTION_EXTENDED",
    "TEMPORARY_ENTITLEMENT_GRANT",
    "REFUND_REVERSED",
})
REFUND_TYPES = frozenset({"REFUND"})
# RevenueCat reports a store refund as CANCELLATION with this reason; access ends at once.
REFUND_CANCEL_REASONS = frozenset({"CUSTOMER_SUPPORT"})
HANDLED_TYPES = GRANT_TYPES | REFUND_TYPES | {"CANCELLATION", "BILLING_ISSUE", "EXPIRATION", "TRANSFER"}


def _ms(value: Any) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _uuid(value: Any) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def _known_users(db: AsyncSession, ids: list[Any]) -> list[uuid.UUID]:
    """Our users among RevenueCat ids, in the order given (anonymous ids are skipped)."""
    candidates = list(dict.fromkeys(u for u in (_uuid(i) for i in ids) if u is not None))
    if not candidates:
        return []
    found = set((await db.scalars(select(User.id).where(User.id.in_(candidates)))).all())
    return [c for c in candidates if c in found]


def _entitlement_ids(event: dict) -> list[str]:
    ids = event.get("entitlement_ids")
    if isinstance(ids, list) and ids:
        return [i for i in ids if isinstance(i, str)]
    single = event.get("entitlement_id")
    return [single] if isinstance(single, str) and single else [PREMIUM]


def store_state(event: dict, now: datetime) -> tuple[str, datetime | None, str | None]:
    """(status, expires_at, product_id) an event leaves the entitlement in."""
    kind = event.get("type")
    expires_at = _ms(event.get("expiration_at_ms"))
    product_id = event.get("new_product_id") if kind == "PRODUCT_CHANGE" else None
    product_id = product_id or event.get("product_id")
    if kind in REFUND_TYPES or (kind == "CANCELLATION" and event.get("cancel_reason") in REFUND_CANCEL_REASONS):
        return REVOKED, now, product_id
    if kind == "EXPIRATION":
        return EXPIRED, min(expires_at, now) if expires_at else now, product_id
    if kind == "BILLING_ISSUE":
        grace = _ms(event.get("grace_period_expiration_at_ms"))
        ends = max((d for d in (expires_at, grace) if d is not None), default=None)
        return ACTIVE, ends, product_id
    # Grants, and a plain CANCELLATION (auto-renew off): active until the period ends.
    return ACTIVE, expires_at, product_id


async def handle_revenuecat_event(
    db: AsyncSession, payload: Any, *, now: datetime | None = None
) -> dict[str, str]:
    now = now or datetime.now(UTC)
    event = payload.get("event") if isinstance(payload, dict) else None
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not event["id"]:
        raise refusal(400, "Not a RevenueCat webhook event", {"reason": "invalid_revenuecat_event"})

    event_id = event["id"][:128]
    kind = str(event.get("type") or "UNKNOWN")[:64]
    app_user_id = event.get("app_user_id")
    record = RevenueCatWebhookEvent(
        event_id=event_id,
        event_type=kind,
        app_user_id=app_user_id[:200] if isinstance(app_user_id, str) else None,
        outcome="processing",
        event_at=_ms(event.get("event_timestamp_ms")),
        received_at=now,
    )
    if await db.get(RevenueCatWebhookEvent, event_id) is not None:
        return {"status": "duplicate", "event_id": event_id}
    db.add(record)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return {"status": "duplicate", "event_id": event_id}

    record.outcome = await _apply(db, event, kind, now)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return {"status": "duplicate", "event_id": event_id}
    if record.outcome in {"unknown_user", "ignored", "sync_degraded"}:
        logger.warning("RevenueCat event %s (%s): %s", event_id, kind, record.outcome)
    return {"status": record.outcome, "event_id": event_id}


async def _apply(db: AsyncSession, event: dict, kind: str, now: datetime) -> str:
    if kind not in HANDLED_TYPES:
        return "ignored"

    if kind == "TRANSFER":
        # The event carries no expiry: ask RevenueCat for each side's current state.
        users = await _known_users(
            db, list(event.get("transferred_from") or []) + list(event.get("transferred_to") or [])
        )
        if not users:
            return "unknown_user"
        degraded = False
        for user_id in users:
            for entitlement_id in _entitlement_ids(event):
                _, unavailable = await EntitlementService.sync(db, user_id, entitlement_id)
                degraded = degraded or unavailable
        return "sync_degraded" if degraded else "synced"

    users = await _known_users(
        db, [event.get("app_user_id"), event.get("original_app_user_id"), *(event.get("aliases") or [])]
    )
    if not users:
        return "unknown_user"
    user_id = users[0]
    await lock_users(db, user_id)
    status, expires_at, product_id = store_state(event, now)
    event_at = _ms(event.get("event_timestamp_ms"))
    outcomes = {
        await EntitlementService.apply_store_event(
            db,
            user_id,
            entitlement_id,
            status=status,
            expires_at=expires_at,
            product_id=product_id,
            event_at=event_at,
            now=now,
        )
        for entitlement_id in _entitlement_ids(event)
    }
    return "applied" if "applied" in outcomes else sorted(outcomes)[0]
