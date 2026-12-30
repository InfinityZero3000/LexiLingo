"""A device re-registered by a different account must change owner."""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.models.user import User, UserDevice
from app.routes.devices import register_device
from app.schemas.devices import DeviceRegisterRequest


class _Result:
    def __init__(self, row):
        self._row = row

    def scalar_one(self):
        return self._row


class _FakeDb:
    def __init__(self):
        self.statements = []
        now = datetime.now(timezone.utc)
        self.row = SimpleNamespace(
            id=uuid4(),
            device_id="dev-1",
            device_type="android",
            device_name=None,
            fcm_token=None,
            last_active=now,
            created_at=now,
        )

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    async def execute(self, stmt):
        self.statements.append(stmt)
        return _Result(self.row)

    async def commit(self):
        return None

    async def refresh(self, _row):
        return None


async def test_upsert_moves_device_to_the_registering_user():
    db = _FakeDb()
    user = SimpleNamespace(id=uuid4())
    request = DeviceRegisterRequest(device_id="dev-1", device_type="android")

    await register_device(request, BackgroundTasks(), db=db, current_user=user)

    sql = str(db.statements[0].compile(dialect=postgresql.dialect()))
    update_clause = sql.split("DO UPDATE SET", 1)[1]
    assert "user_id" in update_clause
    assert "device_type" in update_clause


async def _register(db_session, user, device_id, token=None):
    # The app names a device at sign-in without a token and sends the token later.
    request = DeviceRegisterRequest(device_id=device_id, device_type="android", fcm_token=token)
    await register_device(request, BackgroundTasks(), db=db_session, current_user=user)


async def _devices(db_session) -> dict[str, tuple]:
    rows = await db_session.execute(select(UserDevice.device_id, UserDevice.user_id, UserDevice.fcm_token))
    return {device_id: (user_id, token) for device_id, user_id, token in rows}


@pytest.fixture
async def two_learners(db_session):
    learners = [
        User(email=f"{name}@example.org", username=name, hashed_password="x")
        for name in (f"dev-a-{uuid4().hex[:8]}", f"dev-b-{uuid4().hex[:8]}")
    ]
    db_session.add_all(learners)
    await db_session.commit()
    return learners


async def test_reregister_without_token_keeps_the_stored_token(db_session, two_learners):
    a, _ = two_learners
    await _register(db_session, a, "dev-1", "tok-a")
    await _register(db_session, a, "dev-1")
    assert await _devices(db_session) == {"dev-1": (a.id, "tok-a")}


async def test_a_device_changing_owner_does_not_carry_the_old_owners_token(db_session, two_learners):
    a, b = two_learners
    await _register(db_session, a, "dev-1", "tok-a")
    await _register(db_session, b, "dev-1")
    assert await _devices(db_session) == {"dev-1": (b.id, None)}

    await _register(db_session, b, "dev-1", "tok-b")
    assert await _devices(db_session) == {"dev-1": (b.id, "tok-b")}


async def test_a_token_stays_on_the_last_device_row_that_registered_it(db_session, two_learners):
    a, b = two_learners
    await _register(db_session, a, "old-id", "tok-phone")
    await _register(db_session, a, "tablet", "tok-tablet")
    # Same install after its device id changed, then handed to another account.
    await _register(db_session, a, "new-id", "tok-phone")
    assert await _devices(db_session) == {
        "old-id": (a.id, None), "new-id": (a.id, "tok-phone"), "tablet": (a.id, "tok-tablet"),
    }
    await _register(db_session, b, "other-id", "tok-phone")
    devices = await _devices(db_session)
    assert devices["new-id"] == (a.id, None)
    assert devices["other-id"] == (b.id, "tok-phone")
