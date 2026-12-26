"""A deleted account's data leaves ai-service too, and nobody else's does."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, func, select

from app.models.user import RefreshToken, User, UserDevice
from app.services import ai_data_purge


async def _user(db) -> User:
    tag = uuid.uuid4().hex[:12]
    user = User(email=f"{tag}@example.com", username=tag, hashed_password="x")
    db.add(user)
    await db.flush()
    return user


def _ai_service(monkeypatch, owners: list) -> list[str]:
    purged: list[str] = []

    async def call(method: str, path: str, json: dict | None = None) -> dict:
        if path == "owners":
            return {"user_ids": [str(o) for o in owners]}
        purged.extend(json["user_ids"])
        return {"deleted": {"lexi_messages": len(json["user_ids"])}}

    monkeypatch.setattr(ai_data_purge, "_call", call)
    return purged


@pytest.mark.asyncio
async def test_the_sweep_purges_only_accounts_that_no_longer_exist(db_session, monkeypatch):
    user = await _user(db_session)
    await db_session.commit()
    gone = [uuid.uuid4() for _ in range(3)]
    monkeypatch.setattr(ai_data_purge, "_BATCH", 2)
    purged = _ai_service(monkeypatch, [user.id, *gone])

    assert await ai_data_purge.sweep_deleted_accounts(db_session) == {"owners": 4, "purged": 3}
    assert purged == [str(u) for u in gone]


@pytest.mark.asyncio
async def test_the_sweep_refuses_when_it_knows_none_of_the_owners(db_session, monkeypatch):
    """That is what a restored or staging database looks like."""
    purged = _ai_service(monkeypatch, [uuid.uuid4(), uuid.uuid4()])
    assert (await ai_data_purge.sweep_deleted_accounts(db_session))["purged"] == 0
    assert purged == []


def test_a_purge_that_cannot_be_queued_does_not_fail_the_deletion(monkeypatch):
    from app.tasks import account_purge

    def down(*_args, **_kwargs):
        raise ConnectionError("broker down")

    monkeypatch.setattr(account_purge.purge_deleted_account, "apply_async", down)
    ai_data_purge.queue_ai_data_purge(uuid.uuid4())


def test_a_failed_purge_is_retried(monkeypatch):
    from app.tasks import account_purge

    monkeypatch.setattr(account_purge, "purge_ai_data", AsyncMock(side_effect=ConnectionError("ai-service down")))
    task = account_purge.purge_deleted_account
    assert task.max_retries == 8
    result = task.apply(args=["u"], retries=8)
    assert isinstance(result.result, ConnectionError)


@pytest.mark.asyncio
async def test_devices_and_sessions_go_with_the_user_row(db_session):
    user = await _user(db_session)
    now = datetime.now(timezone.utc)
    db_session.add(UserDevice(user_id=user.id, device_id=uuid.uuid4().hex, device_type="web"))
    db_session.add(RefreshToken(user_id=user.id, token_hash=uuid.uuid4().hex, expires_at=now + timedelta(days=1)))
    await db_session.flush()

    await db_session.execute(delete(User).where(User.id == user.id))

    for model in (UserDevice, RefreshToken):
        left = await db_session.scalar(select(func.count()).select_from(model).where(model.user_id == user.id))
        assert left == 0, model.__tablename__
