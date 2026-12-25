"""Premium is decided once (`EntitlementService.is_active`), honours expiry, and is kept
current by the RevenueCat webhook. Runs against the real test database."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.entitlement import RevenueCatWebhookEvent, UserEntitlement
from app.services.entitlement_service import EntitlementService

WEBHOOK = "/api/v1/entitlements/revenuecat/webhook"
SECRET = "rc-webhook-secret-for-tests"


def _ms(value: datetime) -> int:
    return int(value.timestamp() * 1000)


def _event(user_id, kind: str, *, expires: datetime | None = None, at: datetime | None = None, **extra) -> dict:
    at = at or datetime.now(UTC)
    event = {
        "id": extra.pop("id", str(uuid.uuid4())),
        "type": kind,
        "app_user_id": str(user_id),
        "original_app_user_id": str(user_id),
        "aliases": [str(user_id)],
        "entitlement_ids": ["premium"],
        "product_id": "lexilingo_premium_monthly",
        "event_timestamp_ms": _ms(at),
        "expiration_at_ms": _ms(expires) if expires else None,
        "environment": "PRODUCTION",
    }
    event.update(extra)
    return {"api_version": "1.0", "event": event}


@pytest.fixture
def webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "REVENUECAT_WEBHOOK_SECRET", SECRET)
    return {"Authorization": SECRET}


async def _row(db, user_id) -> UserEntitlement | None:
    return (
        await db.execute(
            select(UserEntitlement)
            .where(UserEntitlement.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _store(db, user_id, *, status="active", expires_at=None, source="revenuecat") -> None:
    db.add(UserEntitlement(
        user_id=user_id, entitlement_id="premium", status=status,
        expires_at=expires_at, source=source, product_id="p",
    ))
    await db.commit()


# ── expiry is honoured by every reader ────────────────────────────────────

@pytest.mark.asyncio
async def test_expired_subscription_is_not_premium_anywhere(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    await _store(db_session, test_user.id, expires_at=datetime.now(UTC) - timedelta(minutes=1))
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN", "t" * 32)

    me = await async_client.get("/api/v1/entitlements/me", headers=auth_headers)
    assert me.status_code == 200
    assert me.json()["active"] is False

    internal = await async_client.get(
        f"/api/v1/internal/entitlements/{test_user.id}",
        headers={
            "X-Lexilingo-Service-Token": "t" * 32,
            "X-Lexilingo-Audience": settings.LEARNER_STATE_INTERNAL_AUDIENCE,
        },
    )
    assert internal.status_code == 200
    assert internal.json()["active"] is False

    assert await EntitlementService.is_active(db_session, test_user.id) is False


@pytest.mark.asyncio
async def test_running_subscription_is_premium(async_client, db_session, test_user, auth_headers):
    await _store(db_session, test_user.id, expires_at=datetime.now(UTC) + timedelta(days=3))
    me = await async_client.get("/api/v1/entitlements/me", headers=auth_headers)
    assert me.json()["active"] is True


def test_row_is_active_reads_status_and_expiry():
    now = datetime.now(UTC)
    row = UserEntitlement(status="active", expires_at=now + timedelta(seconds=1))
    assert EntitlementService.row_is_active(row, now)
    assert not EntitlementService.row_is_active(row, now + timedelta(seconds=2))
    assert EntitlementService.row_is_active(UserEntitlement(status="active", expires_at=None), now)
    assert not EntitlementService.row_is_active(UserEntitlement(status="revoked", expires_at=None), now)
    assert not EntitlementService.row_is_active(None, now)


# ── webhook authentication ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_webhook_refuses_when_no_secret_is_configured(async_client, test_user, monkeypatch):
    monkeypatch.setattr(settings, "REVENUECAT_WEBHOOK_SECRET", None)
    response = await async_client.post(
        WEBHOOK, json=_event(test_user.id, "INITIAL_PURCHASE"), headers={"Authorization": "anything"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["details"]["reason"] == "revenuecat_not_configured"


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{}, {"Authorization": "wrong"}, {"Authorization": f"{SECRET}x"}])
async def test_webhook_refuses_missing_or_wrong_authorization(
    async_client, db_session, test_user, webhook_secret, headers
):
    expires = datetime.now(UTC) + timedelta(days=30)
    response = await async_client.post(
        WEBHOOK, json=_event(test_user.id, "INITIAL_PURCHASE", expires=expires), headers=headers
    )
    assert response.status_code == 401
    assert await _row(db_session, test_user.id) is None


@pytest.mark.asyncio
async def test_webhook_accepts_bearer_form(async_client, db_session, test_user, webhook_secret):
    expires = datetime.now(UTC) + timedelta(days=30)
    response = await async_client.post(
        WEBHOOK,
        json=_event(test_user.id, "INITIAL_PURCHASE", expires=expires),
        headers={"Authorization": f"Bearer {SECRET}"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "applied"


@pytest.mark.asyncio
async def test_webhook_rejects_a_body_that_is_not_an_event(async_client, webhook_secret):
    response = await async_client.post(WEBHOOK, json={"nope": 1}, headers=webhook_secret)
    assert response.status_code == 400
    assert response.json()["error"]["details"]["reason"] == "invalid_revenuecat_event"


# ── event types ───────────────────────────────────────────────────────────

async def _post(client, headers, payload) -> dict:
    response = await client.post(WEBHOOK, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    ["INITIAL_PURCHASE", "RENEWAL", "UNCANCELLATION", "NON_RENEWING_PURCHASE", "SUBSCRIPTION_EXTENDED"],
)
async def test_grant_events_make_the_user_premium_until_expiry(
    async_client, db_session, test_user, webhook_secret, kind
):
    expires = datetime.now(UTC) + timedelta(days=30)
    body = await _post(async_client, webhook_secret, _event(test_user.id, kind, expires=expires))
    assert body["status"] == "applied"
    row = await _row(db_session, test_user.id)
    assert row.status == "active" and row.source == "revenuecat"
    assert abs((row.expires_at - expires).total_seconds()) < 1
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_product_change_records_the_new_product(async_client, db_session, test_user, webhook_secret):
    expires = datetime.now(UTC) + timedelta(days=30)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "PRODUCT_CHANGE", expires=expires, new_product_id="lexilingo_premium_yearly"),
    )
    row = await _row(db_session, test_user.id)
    assert row.product_id == "lexilingo_premium_yearly"
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_cancellation_keeps_premium_until_the_period_ends(
    async_client, db_session, test_user, webhook_secret
):
    now = datetime.now(UTC)
    expires = now + timedelta(days=10)
    await _post(async_client, webhook_secret, _event(test_user.id, "INITIAL_PURCHASE", expires=expires, at=now))
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "CANCELLATION", expires=expires, at=now + timedelta(seconds=5), cancel_reason="UNSUBSCRIBE"),
    )
    assert await EntitlementService.is_active(db_session, test_user.id)
    assert not await EntitlementService.is_active(db_session, test_user.id, now=expires + timedelta(seconds=1))


@pytest.mark.asyncio
async def test_expiration_ends_premium(async_client, db_session, test_user, webhook_secret):
    now = datetime.now(UTC)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "INITIAL_PURCHASE", expires=now + timedelta(days=1), at=now - timedelta(days=30)),
    )
    await _post(async_client, webhook_secret, _event(test_user.id, "EXPIRATION", expires=now, at=now))
    row = await _row(db_session, test_user.id)
    assert row.status == "expired"
    assert not await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_billing_issue_keeps_premium_through_the_grace_period(
    async_client, db_session, test_user, webhook_secret
):
    now = datetime.now(UTC)
    grace = now + timedelta(days=6)
    await _post(
        async_client, webhook_secret,
        _event(
            test_user.id, "BILLING_ISSUE", expires=now - timedelta(minutes=1),
            grace_period_expiration_at_ms=_ms(grace),
        ),
    )
    assert await EntitlementService.is_active(db_session, test_user.id)
    assert not await EntitlementService.is_active(db_session, test_user.id, now=grace + timedelta(seconds=1))


@pytest.mark.asyncio
@pytest.mark.parametrize("refund", [{"type": "REFUND"}, {"type": "CANCELLATION", "cancel_reason": "CUSTOMER_SUPPORT"}])
async def test_refund_revokes_now(async_client, db_session, test_user, webhook_secret, refund):
    now = datetime.now(UTC)
    expires = now + timedelta(days=20)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "INITIAL_PURCHASE", expires=expires, at=now - timedelta(days=1)),
    )
    kind = refund.pop("type")
    await _post(async_client, webhook_secret, _event(test_user.id, kind, expires=expires, at=now, **refund))
    row = await _row(db_session, test_user.id)
    assert row.status == "revoked"
    assert not await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_an_older_event_delivered_late_does_not_undo_a_newer_one(
    async_client, db_session, test_user, webhook_secret
):
    now = datetime.now(UTC)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "RENEWAL", expires=now + timedelta(days=30), at=now),
    )
    body = await _post(
        async_client, webhook_secret,
        _event(test_user.id, "EXPIRATION", expires=now - timedelta(days=1), at=now - timedelta(days=1)),
    )
    assert body["status"] == "stale"
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_store_expiry_does_not_end_a_running_admin_grant(
    async_client, db_session, test_user, webhook_secret
):
    await _store(db_session, test_user.id, source="admin", expires_at=datetime.now(UTC) + timedelta(days=5))
    body = await _post(async_client, webhook_secret, _event(test_user.id, "EXPIRATION"))
    assert body["status"] == "kept_admin"
    assert await EntitlementService.is_active(db_session, test_user.id)


# ── idempotency, unknown users and types ──────────────────────────────────

@pytest.mark.asyncio
async def test_replayed_event_is_applied_once(async_client, db_session, test_user, webhook_secret):
    now = datetime.now(UTC)
    payload = _event(test_user.id, "INITIAL_PURCHASE", expires=now + timedelta(days=30), at=now)
    assert (await _post(async_client, webhook_secret, payload))["status"] == "applied"

    # Something else ends premium in between; a replay of the purchase must not bring it back.
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "REFUND", at=now + timedelta(seconds=1)),
    )
    assert (await _post(async_client, webhook_secret, payload))["status"] == "duplicate"
    assert not await EntitlementService.is_active(db_session, test_user.id)
    count = await db_session.scalar(
        select(func.count()).select_from(RevenueCatWebhookEvent).where(
            RevenueCatWebhookEvent.event_id == payload["event"]["id"]
        )
    )
    assert count == 1


@pytest.mark.asyncio
async def test_unknown_user_is_answered_200_and_recorded(async_client, db_session, webhook_secret):
    payload = _event("$RCAnonymousID:abc", "INITIAL_PURCHASE", aliases=["$RCAnonymousID:abc", str(uuid.uuid4())])
    body = await _post(async_client, webhook_secret, payload)
    assert body["status"] == "unknown_user"
    stored = await db_session.get(RevenueCatWebhookEvent, payload["event"]["id"])
    assert stored.outcome == "unknown_user"
    assert (await _post(async_client, webhook_secret, payload))["status"] == "duplicate"


@pytest.mark.asyncio
async def test_alias_maps_an_anonymous_id_to_our_user(async_client, db_session, test_user, webhook_secret):
    payload = _event(
        "$RCAnonymousID:xyz", "INITIAL_PURCHASE", expires=datetime.now(UTC) + timedelta(days=30),
        original_app_user_id="$RCAnonymousID:xyz", aliases=["$RCAnonymousID:xyz", str(test_user.id)],
    )
    assert (await _post(async_client, webhook_secret, payload))["status"] == "applied"
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["TEST", "SUBSCRIPTION_PAUSED", "SOMETHING_NEW"])
async def test_unknown_or_informational_types_are_ignored(
    async_client, db_session, test_user, webhook_secret, kind
):
    body = await _post(async_client, webhook_secret, _event(test_user.id, kind))
    assert body["status"] == "ignored"
    assert await _row(db_session, test_user.id) is None


@pytest.mark.asyncio
async def test_event_for_another_entitlement_does_not_touch_premium(
    async_client, db_session, test_user, webhook_secret
):
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "INITIAL_PURCHASE", expires=datetime.now(UTC) + timedelta(days=3), entitlement_ids=["other"]),
    )
    assert not await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_prune_drops_old_event_ids_only(db_session):
    now = datetime.now(UTC)
    db_session.add_all([
        RevenueCatWebhookEvent(event_id="old", event_type="RENEWAL", outcome="applied", received_at=now - timedelta(days=91)),
        RevenueCatWebhookEvent(event_id="new", event_type="RENEWAL", outcome="applied", received_at=now - timedelta(days=1)),
    ])
    await db_session.commit()
    assert await EntitlementService.prune_webhook_events(db_session, now=now) == 1
    assert await db_session.get(RevenueCatWebhookEvent, "new") is not None
