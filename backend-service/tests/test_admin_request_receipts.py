"""A resent admin gift or wallet adjustment is applied once (Postgres: the race needs real row locks)."""
import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import get_db
from app.crud.gamification import ShopCRUD
from app.main import app
from app.models.app_setting import AdminGemGrant, AdminRequestReceipt, AppSetting
from app.models.gamification import ShopItem, UserInventory, UserWallet, WalletTransaction
from app.models.notification import Notification
from app.models.rbac import AuditLog

GEMS = {"gift_type": "gems", "amount": 100, "reason": "support goodwill"}


@pytest.fixture
async def client(db_engine, admin_headers):
    """One database session per request, as in production; `async_client` shares one."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def per_request():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = per_request
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=admin_headers) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def rows(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession)

    async def count(model, *where):
        async with factory() as session:
            return await session.scalar(select(func.count()).select_from(model).where(*where))

    return count


@pytest.fixture
async def item(db_session):
    shop_item = ShopItem(name=f"Hint {uuid4().hex[:6]}", description="d", item_type="hint_pack", price_gems=0, is_available=True)
    db_session.add(shop_item)
    await db_session.commit()
    return shop_item


def _key():
    return {"X-Idempotency-Key": str(uuid4())}


async def _gems(db_engine, user_id):
    async with AsyncSession(db_engine) as session:
        return await session.scalar(select(UserWallet.gems).where(UserWallet.user_id == user_id))


async def _quantities(db_engine, user_id):
    async with AsyncSession(db_engine) as session:
        return list(await session.scalars(select(UserInventory.quantity).where(UserInventory.user_id == user_id)))


async def test_a_resent_gift_returns_the_first_answer_and_gives_nothing_more(client, rows, db_engine, test_user):
    url, headers = f"/api/v1/admin/users/{test_user.id}/gift", _key()
    first = await client.post(url, json=GEMS, headers=headers)
    again = await client.post(url, json=GEMS, headers=headers)

    assert first.status_code == again.status_code == 200, first.text
    assert again.json()["data"] == first.json()["data"]
    assert await _gems(db_engine, test_user.id) == 100
    for model in (AdminGemGrant, WalletTransaction, Notification, AdminRequestReceipt):
        assert await rows(model) == 1, model
    assert await rows(AuditLog) == 1


async def test_simultaneous_copies_of_one_gift_are_applied_once(client, rows, db_engine, test_user):
    url, headers = f"/api/v1/admin/users/{test_user.id}/gift", _key()
    answers = await asyncio.gather(*(client.post(url, json=GEMS, headers=headers) for _ in range(5)))

    assert [a.status_code for a in answers] == [200] * 5
    assert await _gems(db_engine, test_user.id) == 100
    assert await rows(AdminGemGrant) == 1


async def test_a_key_cannot_carry_a_different_request(client, db_engine, test_user):
    url, headers = f"/api/v1/admin/users/{test_user.id}/gift", _key()
    await client.post(url, json=GEMS, headers=headers)
    other = await client.post(url, json={**GEMS, "amount": 5}, headers=headers)

    assert other.status_code == 409
    assert other.json()["error"]["details"] == {"reason": "idempotency_key_reused"}
    assert await _gems(db_engine, test_user.id) == 100


async def test_a_failed_notification_undoes_the_gift_and_the_retry_works(client, rows, db_engine, test_user):
    url, headers = f"/api/v1/admin/users/{test_user.id}/gift", _key()
    with patch("app.models.notification.Notification", autospec=True, side_effect=RuntimeError("down")):
        assert (await client.post(url, json=GEMS, headers=headers)).status_code == 500
    assert await _gems(db_engine, test_user.id) in (None, 0)
    assert await rows(AdminGemGrant) == await rows(AuditLog, AuditLog.action == "gift") == 0

    assert (await client.post(url, json=GEMS, headers=headers)).status_code == 200
    assert await _gems(db_engine, test_user.id) == 100


async def test_clients_that_send_no_key_still_work(client, db_engine, test_user):
    url = f"/api/v1/admin/users/{test_user.id}/gift"
    for _ in range(2):
        assert (await client.post(url, json=GEMS)).status_code == 200
    assert await _gems(db_engine, test_user.id) == 200


async def test_item_gifts_and_a_purchase_at_once_lose_nothing(client, db_engine, test_user, item):
    url = f"/api/v1/admin/users/{test_user.id}/gift"
    body = {"gift_type": "shop_item", "shop_item_id": str(item.id), "amount": 2, "reason": "support goodwill"}

    async def buy():
        async with AsyncSession(db_engine, expire_on_commit=False) as session:
            return await ShopCRUD.purchase_item(session, test_user.id, item.id, 1)

    *gifts, bought = await asyncio.gather(*(client.post(url, json=body, headers=_key()) for _ in range(4)), buy())

    assert [g.status_code for g in gifts] == [200] * 4
    assert bought[0] is not None, bought[1]
    assert await _quantities(db_engine, test_user.id) == [9]


async def test_different_gifts_at_once_cannot_overspend_the_daily_budget(client, db_session, db_engine, test_user):
    db_session.add(AppSetting(key="gems.daily_budget.admin", value=300))
    await db_session.commit()
    url = f"/api/v1/admin/users/{test_user.id}/gift"
    answers = await asyncio.gather(*(client.post(url, json=GEMS, headers=_key()) for _ in range(5)))
    assert sorted(a.status_code for a in answers) == [200, 200, 200, 400, 400]
    assert await _gems(db_engine, test_user.id) == 300


async def test_a_resent_adjustment_reports_the_balance_it_produced(client, rows, db_engine, test_user, super_admin_headers):
    url, headers = f"/api/v1/admin/users/{test_user.id}/wallet/adjust", {**super_admin_headers, **_key()}
    body = {"delta": 30, "reason": "lost reward"}
    first = await client.post(url, json=body, headers=headers)
    await client.post(url, json={**body, "delta": 5}, headers={**super_admin_headers, **_key()})
    again = await client.post(url, json=body, headers=headers)

    assert first.json()["data"] == again.json()["data"] == {"balance": 30, "delta": 30}
    assert await _gems(db_engine, test_user.id) == 35
    assert await rows(WalletTransaction) == 2


async def test_a_refused_adjustment_leaves_its_key_free(client, db_engine, test_user, super_admin_headers):
    url, headers = f"/api/v1/admin/users/{test_user.id}/wallet/adjust", {**super_admin_headers, **_key()}
    body = {"delta": -30, "reason": "take back gems"}
    assert (await client.post(url, json=body, headers=headers)).status_code == 400
    await client.post(url, json={"delta": 50, "reason": "lost reward"}, headers=super_admin_headers)
    assert (await client.post(url, json=body, headers=headers)).status_code == 200
    assert await _gems(db_engine, test_user.id) == 20
