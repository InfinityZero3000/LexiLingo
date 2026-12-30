"""Premium is decided once (`EntitlementService.is_active`), honours expiry, and is kept
current by the RevenueCat webhook. Runs against the real test database."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.entitlement import RevenueCatWebhookEvent, UserEntitlement
from app.models.user import User
from app.services.entitlement_service import EntitlementService
from app.services.revenuecat_client import RevenueCatUnavailableError
from app.services.revenuecat_webhook import handle_revenuecat_event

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


# ── review follow-ups: transfer, other products, missing expiry, retries ──

async def _second_user(db) -> uuid.UUID:
    user = User(email="second@example.com", username="second_user", hashed_password="x", is_active=True)
    db.add(user)
    await db.commit()
    return user.id


async def _event_rows(db, event_id: str) -> int:
    return await db.scalar(
        select(func.count()).select_from(RevenueCatWebhookEvent).where(RevenueCatWebhookEvent.event_id == event_id)
    )


def _transfer(from_id, to_id) -> dict:
    payload = _event(to_id, "TRANSFER")
    payload["event"].update(transferred_from=[str(from_id)], transferred_to=[str(to_id)])
    return payload


@pytest.mark.asyncio
async def test_transfer_with_revenuecat_down_answers_503_and_records_nothing(
    async_client, db_session, test_user, webhook_secret
):
    other = await _second_user(db_session)
    payload = _transfer(test_user.id, other)
    with patch.object(
        EntitlementService, "fetch_grant", autospec=True, side_effect=RevenueCatUnavailableError("down")
    ):
        response = await async_client.post(WEBHOOK, json=payload, headers=webhook_secret)
    assert response.status_code == 503
    assert response.json()["error"]["details"]["reason"] == "revenuecat_unavailable"
    assert await _event_rows(db_session, payload["event"]["id"]) == 0


@pytest.mark.asyncio
async def test_transfer_that_fails_halfway_commits_nothing(db_session, test_user):
    other = await _second_user(db_session)
    uid = test_user.id
    payload = _transfer(uid, other)
    future = (datetime.now(UTC) + timedelta(days=9)).isoformat()
    with patch.object(
        EntitlementService, "fetch_grant", autospec=True,
        side_effect=[{"product_identifier": "m", "expires_date": future}, RuntimeError("boom")],
    ):
        with pytest.raises(RuntimeError):
            await handle_revenuecat_event(db_session, payload)
    assert await _event_rows(db_session, payload["event"]["id"]) == 0
    assert await _row(db_session, uid) is None


@pytest.mark.asyncio
async def test_transfer_moves_premium_to_the_new_account(async_client, db_session, test_user, webhook_secret):
    other = await _second_user(db_session)
    uid = test_user.id
    await _store(db_session, uid, expires_at=datetime.now(UTC) + timedelta(days=9))
    future = (datetime.now(UTC) + timedelta(days=9)).isoformat().replace("+00:00", "Z")

    async def fake_fetch(user_id, entitlement_id="premium", *, client=None):
        return {"product_identifier": "m", "expires_date": future} if user_id == other else None

    with patch.object(EntitlementService, "fetch_grant", autospec=True, side_effect=fake_fetch):
        body = await _post(async_client, webhook_secret, _transfer(uid, other))
    assert body["status"] == "synced"
    assert not await EntitlementService.is_active(db_session, uid)
    assert await EntitlementService.is_active(db_session, other)


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["EXPIRATION", "REFUND"])
async def test_a_monthly_plan_ending_does_not_end_a_lifetime_purchase(
    async_client, db_session, test_user, webhook_secret, ending
):
    now = datetime.now(UTC)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "NON_RENEWING_PURCHASE", at=now - timedelta(days=2), product_id="lifetime"),
    )
    body = await _post(
        async_client, webhook_secret,
        _event(test_user.id, ending, expires=now, at=now, product_id="lexilingo_premium_monthly"),
    )
    assert body["status"] == "ignored_other_product"
    assert await EntitlementService.is_active(db_session, test_user.id, now=now + timedelta(days=400))


@pytest.mark.asyncio
async def test_a_monthly_renewal_does_not_shorten_a_lifetime_purchase(
    async_client, db_session, test_user, webhook_secret
):
    now = datetime.now(UTC)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "NON_RENEWING_PURCHASE", at=now - timedelta(days=2), product_id="lifetime"),
    )
    body = await _post(
        async_client, webhook_secret,
        _event(test_user.id, "RENEWAL", expires=now + timedelta(days=30), at=now),
    )
    assert body["status"] == "kept_longer"
    assert (await _row(db_session, test_user.id)).expires_at is None


@pytest.mark.asyncio
async def test_crossgrade_ignores_the_old_products_expiry(async_client, db_session, test_user, webhook_secret):
    now = datetime.now(UTC)
    await _post(
        async_client, webhook_secret,
        _event(
            test_user.id, "PRODUCT_CHANGE", expires=now + timedelta(days=365), at=now - timedelta(hours=1),
            new_product_id="lexilingo_premium_yearly",
        ),
    )
    body = await _post(
        async_client, webhook_secret,
        _event(test_user.id, "EXPIRATION", expires=now, at=now, product_id="lexilingo_premium_monthly"),
    )
    assert body["status"] == "ignored_other_product"
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_grant_without_expiry_keeps_the_stored_one(async_client, db_session, test_user, webhook_secret):
    now = datetime.now(UTC)
    expires = now + timedelta(days=5)
    await _post(
        async_client, webhook_secret,
        _event(test_user.id, "INITIAL_PURCHASE", expires=expires, at=now - timedelta(minutes=1)),
    )
    assert (await _post(async_client, webhook_secret, _event(test_user.id, "RENEWAL", at=now)))["status"] == "applied"
    row = await _row(db_session, test_user.id)
    assert abs((row.expires_at - expires).total_seconds()) < 1


@pytest.mark.asyncio
async def test_subscription_grant_without_expiry_and_no_row_is_not_lifetime(
    async_client, db_session, test_user, webhook_secret
):
    body = await _post(async_client, webhook_secret, _event(test_user.id, "INITIAL_PURCHASE"))
    assert body["status"] == "ignored_no_expiry"
    assert await _row(db_session, test_user.id) is None


@pytest.mark.asyncio
async def test_a_failed_final_commit_is_retried_not_reported_duplicate(db_session, test_user, monkeypatch):
    payload = _event(test_user.id, "INITIAL_PURCHASE", expires=datetime.now(UTC) + timedelta(days=3))

    async def failing_commit():
        raise IntegrityError("insert", {}, Exception("conflict"))

    monkeypatch.setattr(db_session, "commit", failing_commit)
    with pytest.raises(HTTPException) as exc:
        await handle_revenuecat_event(db_session, payload)
    assert exc.value.status_code == 503
    assert exc.value.details == {"reason": "revenuecat_retry"}


@pytest.mark.asyncio
async def test_sandbox_events_can_be_refused(async_client, db_session, test_user, webhook_secret, monkeypatch):
    monkeypatch.setattr(settings, "REVENUECAT_ACCEPT_SANDBOX", False)
    payload = _event(
        test_user.id, "INITIAL_PURCHASE", expires=datetime.now(UTC) + timedelta(days=3), environment="SANDBOX"
    )
    assert (await _post(async_client, webhook_secret, payload))["status"] == "ignored_sandbox"
    stored = await db_session.get(RevenueCatWebhookEvent, payload["event"]["id"])
    assert stored.environment == "SANDBOX"
    assert not await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_two_of_our_users_in_aliases_is_ambiguous(async_client, db_session, test_user, webhook_secret):
    other = await _second_user(db_session)
    payload = _event(
        "$RCAnonymousID:q", "INITIAL_PURCHASE", expires=datetime.now(UTC) + timedelta(days=3),
        original_app_user_id="$RCAnonymousID:q", aliases=[str(test_user.id), str(other)],
    )
    assert (await _post(async_client, webhook_secret, payload))["status"] == "ambiguous_user"


@pytest.mark.asyncio
async def test_malformed_alias_list_is_tolerated(async_client, test_user, webhook_secret):
    payload = _event("$RCAnonymousID:q", "RENEWAL", original_app_user_id=None, aliases="not-a-list")
    assert (await _post(async_client, webhook_secret, payload))["status"] == "unknown_user"


@pytest.mark.asyncio
async def test_secret_of_whitespace_counts_as_unset(async_client, test_user, monkeypatch):
    monkeypatch.setattr(settings, "REVENUECAT_WEBHOOK_SECRET", "   ")
    response = await async_client.post(
        WEBHOOK, json=_event(test_user.id, "RENEWAL"), headers={"Authorization": "   "}
    )
    assert response.status_code == 503


# ── a sync and the webhook at the same time ───────────────────────────────

class _Store:
    """RevenueCat's answer as it was when the read began; `during` runs before it arrives."""

    def __init__(self, entitlements: dict, during=None):
        self._entitlements, self._during = entitlements, during

    async def get_subscriber_entitlements(self, app_user_id: str) -> dict[str, dict]:
        if self._during:
            await self._during()
        return self._entitlements


@pytest.mark.asyncio
async def test_a_sync_keeps_a_purchase_applied_while_it_was_reading(db_engine, db_session, test_user):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    expires = datetime.now(UTC) + timedelta(days=30)

    async def purchase() -> None:
        await asyncio.sleep(0.005)  # events are stamped in whole milliseconds: be past the read's start
        async with maker() as other:
            result = await handle_revenuecat_event(other, _event(test_user.id, "INITIAL_PURCHASE", expires=expires))
            assert result["status"] == "applied"

    row, degraded = await EntitlementService.sync(db_session, test_user.id, client=_Store({}, purchase))
    assert (row.status, degraded) == ("active", False)
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_an_event_from_during_the_read_is_applied_when_it_arrives_later(db_session, test_user):
    sent: list[dict] = []

    async def purchase() -> None:
        expires = datetime.now(UTC) + timedelta(days=30)
        # The store stamps whole milliseconds; put it clearly after the read began.
        at = datetime.now(UTC) + timedelta(milliseconds=2)
        sent.append(_event(test_user.id, "INITIAL_PURCHASE", expires=expires, at=at))
        await asyncio.sleep(0.02)

    row, _ = await EntitlementService.sync(db_session, test_user.id, client=_Store({}, purchase))
    assert row.status == "none"
    assert (await handle_revenuecat_event(db_session, sent[0]))["status"] == "applied"
    assert await EntitlementService.is_active(db_session, test_user.id)


@pytest.mark.asyncio
async def test_an_event_older_than_the_sync_is_stale(db_session, test_user):
    now = datetime.now(UTC)
    old = _event(test_user.id, "INITIAL_PURCHASE", expires=now + timedelta(days=30), at=now - timedelta(minutes=1))
    await EntitlementService.sync(db_session, test_user.id, client=_Store({}))
    assert (await handle_revenuecat_event(db_session, old))["status"] == "stale"
    assert not await EntitlementService.is_active(db_session, test_user.id)


# ── products that unlock no entitlement ───────────────────────────────────

NO_ENTITLEMENT = {"entitlement_ids": None, "entitlement_id": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["NON_RENEWING_PURCHASE", "INITIAL_PURCHASE", "CANCELLATION"])
async def test_an_event_that_names_no_entitlement_gives_no_premium(
    async_client, db_session, test_user, webhook_secret, kind
):
    payload = _event(
        test_user.id, kind, product_id="other_product", expires=datetime.now(UTC) + timedelta(days=30),
        **NO_ENTITLEMENT,
    )
    assert (await _post(async_client, webhook_secret, payload))["status"] == "ignored_no_entitlement"
    assert await _row(db_session, test_user.id) is None


@pytest.mark.asyncio
async def test_a_refund_that_names_no_entitlement_ends_only_its_own_product(
    async_client, db_session, test_user, webhook_secret
):
    await _store(db_session, test_user.id, expires_at=datetime.now(UTC) + timedelta(days=9))
    other = _event(test_user.id, "REFUND", product_id="other_product", **NO_ENTITLEMENT)
    assert (await _post(async_client, webhook_secret, other))["status"] == "ignored_other_product"
    assert (await _row(db_session, test_user.id)).status == "active"
    own = _event(test_user.id, "REFUND", product_id="p", **NO_ENTITLEMENT)
    assert (await _post(async_client, webhook_secret, own))["status"] == "applied"
    assert (await _row(db_session, test_user.id)).status == "revoked"


@pytest.mark.asyncio
async def test_a_transfer_names_no_entitlement_and_still_moves_premium(db_session, test_user):
    async def fake_fetch(user_id, entitlement_id="premium", *, client=None):
        return {"product_identifier": "p", "expires_date": None} if entitlement_id == "premium" else None

    payload = _event(test_user.id, "TRANSFER", transferred_from=[], transferred_to=[str(test_user.id)],
                     **NO_ENTITLEMENT)
    with patch.object(EntitlementService, "fetch_grant", side_effect=fake_fetch):
        assert (await handle_revenuecat_event(db_session, payload))["status"] == "synced"
    assert await EntitlementService.is_active(db_session, test_user.id)
