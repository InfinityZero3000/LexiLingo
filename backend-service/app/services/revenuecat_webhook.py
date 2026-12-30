"""RevenueCat webhook events -> entitlement writes, once per event id.

RevenueCat delivers at least once and retries on any non-2xx. An event we can act on, or
know we never will (unknown user or type), is answered 200 and recorded, so a replay
finds the id and does nothing. Anything that might succeed later (RevenueCat REST down
during a TRANSFER, a commit that failed) writes nothing and answers 5xx, so it is
redelivered. The app logs in to RevenueCat with our user id
(`PurchasesService.identifyUser`), so `app_user_id` is a `users.id`. All entitlement
writes go through `EntitlementService`, under the user lock taken before the dedup row.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db_locks import lock_users
from app.core.refusal import refusal
from app.models.entitlement import RevenueCatWebhookEvent
from app.models.user import User
from app.services.entitlement_service import (
    ACTIVE,
    EXPIRED,
    EXPIRY_UNCHANGED,
    PREMIUM,
    REVOKED,
    EntitlementService,
)
from app.services.revenuecat_client import RevenueCatUnavailableError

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
# These end or bound access to the product they name, never to another one the user owns.
PRODUCT_BOUND_TYPES = REFUND_TYPES | {"CANCELLATION", "BILLING_ISSUE", "EXPIRATION"}
HANDLED_TYPES = GRANT_TYPES | PRODUCT_BOUND_TYPES | {"TRANSFER"}
QUIET_OUTCOMES = frozenset({"applied", "synced", "stale"})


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


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _str(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) else None


async def _known_users(db: AsyncSession, ids: list[Any]) -> list[uuid.UUID]:
    """Our users among RevenueCat ids, in the order given (anonymous ids are skipped)."""
    candidates = list(dict.fromkeys(u for u in (_uuid(i) for i in ids) if u is not None))
    if not candidates:
        return []
    found = set((await db.scalars(select(User.id).where(User.id.in_(candidates)))).all())
    return [c for c in candidates if c in found]


async def _resolve_user(db: AsyncSession, event: dict) -> uuid.UUID | str:
    """app_user_id, then original_app_user_id, then the one alias that is ours.
    Returns the user id, or `unknown_user` / `ambiguous_user`."""
    for key in ("app_user_id", "original_app_user_id"):
        found = await _known_users(db, [event.get(key)])
        if found:
            return found[0]
    aliases = await _known_users(db, _list(event.get("aliases")))
    if len(aliases) > 1:
        return "ambiguous_user"
    return aliases[0] if aliases else "unknown_user"


def _entitlement_ids(event: dict) -> list[str]:
    """The entitlements an event names; empty for a product that unlocks none."""
    ids = event.get("entitlement_ids")
    if isinstance(ids, list) and ids:
        return [i for i in ids if isinstance(i, str)]
    single = event.get("entitlement_id")
    return [single] if isinstance(single, str) and single else []


def store_state(event: dict, now: datetime) -> tuple[str, datetime | None | object, str | None]:
    """(status, expires_at, product_id) an event leaves the entitlement in.
    `expires_at` is `EXPIRY_UNCHANGED` when the event carries none: only a non-renewing
    purchase without an expiry is lifetime."""
    kind = event.get("type")
    expires_at = _ms(event.get("expiration_at_ms"))
    product_id = event.get("new_product_id") if kind == "PRODUCT_CHANGE" else None
    product_id = _str(product_id or event.get("product_id"), 200)
    if kind in REFUND_TYPES or (kind == "CANCELLATION" and event.get("cancel_reason") in REFUND_CANCEL_REASONS):
        return REVOKED, now, product_id
    if kind == "EXPIRATION":
        return EXPIRED, min(expires_at, now) if expires_at else now, product_id
    if kind == "BILLING_ISSUE":
        grace = _ms(event.get("grace_period_expiration_at_ms"))
        ends = max((d for d in (expires_at, grace) if d is not None), default=None)
        return ACTIVE, ends or EXPIRY_UNCHANGED, product_id
    if expires_at is None:
        return ACTIVE, None if kind == "NON_RENEWING_PURCHASE" else EXPIRY_UNCHANGED, product_id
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
    if await db.get(RevenueCatWebhookEvent, event_id) is not None:
        return {"status": "duplicate", "event_id": event_id}

    try:
        outcome = await _decide_and_write(db, event, event_id, kind, now)
    except Exception:
        await db.rollback()
        raise
    if outcome == "duplicate":
        return {"status": "duplicate", "event_id": event_id}
    try:
        await db.commit()
    except IntegrityError:
        # Not proof of a replay (the dedup row was flushed already): let RevenueCat retry.
        await db.rollback()
        logger.exception("RevenueCat event %s (%s): commit failed", event_id, kind)
        raise refusal(503, "Could not store the event; retry", {"reason": "revenuecat_retry"})
    if outcome not in QUIET_OUTCOMES:
        logger.warning("RevenueCat event %s (%s): %s", event_id, kind, outcome)
    return {"status": outcome, "event_id": event_id}


async def _decide_and_write(
    db: AsyncSession, event: dict, event_id: str, kind: str, now: datetime
) -> str:
    """Everything that can fail transiently (RevenueCat REST) happens before any write.
    Then: user locks, dedup row, entitlement writes, all in one transaction."""
    environment = _str(event.get("environment"), 16)
    users: list[uuid.UUID] = []
    grants: dict[tuple[uuid.UUID, str], dict | None] = {}

    if kind not in HANDLED_TYPES:
        outcome = "ignored"
    elif environment == "SANDBOX" and not settings.REVENUECAT_ACCEPT_SANDBOX:
        outcome = "ignored_sandbox"
    elif kind == "TRANSFER":
        users = await _known_users(
            db, _list(event.get("transferred_from")) + _list(event.get("transferred_to"))
        )
        outcome = "synced" if users else "unknown_user"
        try:
            for user_id in users:
                for entitlement_id in _entitlement_ids(event) or [PREMIUM]:
                    grants[(user_id, entitlement_id)] = await EntitlementService.fetch_grant(
                        user_id, entitlement_id
                    )
        except RevenueCatUnavailableError:
            raise refusal(503, "RevenueCat is unavailable; retry", {"reason": "revenuecat_unavailable"})
    else:
        resolved = await _resolve_user(db, event)
        if isinstance(resolved, str):
            outcome = resolved
        else:
            users = [resolved]
            outcome = "pending"

    users = sorted(users, key=str)
    if users:
        await lock_users(db, *users)
    if await db.get(RevenueCatWebhookEvent, event_id) is not None:
        return "duplicate"
    record = RevenueCatWebhookEvent(
        event_id=event_id,
        event_type=kind,
        app_user_id=_str(event.get("app_user_id"), 200),
        environment=environment,
        outcome=outcome,
        event_at=_ms(event.get("event_timestamp_ms")),
        received_at=now,
    )
    db.add(record)
    try:
        await db.flush()
    except IntegrityError:
        # A concurrent delivery of the same id committed first.
        await db.rollback()
        return "duplicate"

    if kind == "TRANSFER":
        for (user_id, entitlement_id), grant in grants.items():
            await EntitlementService.write_grant(db, user_id, entitlement_id, grant, read_at=now, now=now)
    elif outcome == "pending":
        record.outcome = await _apply_to_user(db, event, kind, users[0], now)
    return record.outcome


async def _apply_to_user(db: AsyncSession, event: dict, kind: str, user_id: uuid.UUID, now: datetime) -> str:
    status, expires_at, product_id = store_state(event, now)
    entitlement_ids = _entitlement_ids(event)
    if not entitlement_ids:
        if status == ACTIVE:
            return "ignored_no_entitlement"
        # A refund or expiry still ends the premium its product gave.
        entitlement_ids = [PREMIUM]
    outcomes = []
    for entitlement_id in entitlement_ids:
        outcomes.append(
            await EntitlementService.apply_store_event(
                db,
                user_id,
                entitlement_id,
                status=status,
                expires_at=expires_at,
                product_id=product_id,
                event_at=_ms(event.get("event_timestamp_ms")),
                product_bound=kind in PRODUCT_BOUND_TYPES,
                now=now,
            )
        )
    return "applied" if "applied" in outcomes else sorted(outcomes)[0]
