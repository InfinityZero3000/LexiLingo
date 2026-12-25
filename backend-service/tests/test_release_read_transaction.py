"""A finished read gives its connection back; unfinished writes are never committed by it."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select, text

from app.core.database import engine, release_read_transaction
from app.core.dependencies import get_current_user
from app.core.redis import RedisClient
from app.core.security import create_access_token
from app.models.api_cache import APICacheEntry
from app.models.user import User
from app.services.api_cache_service import APICacheService


@pytest.mark.asyncio
async def test_authentication_leaves_no_open_transaction(db_session, test_user):
    token = create_access_token({"sub": str(test_user.id), "role": "user"}, timedelta(minutes=5))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    db_session.expunge_all()

    user = await get_current_user(credentials=creds, db=db_session)

    assert not db_session.in_transaction()
    assert user.id == test_user.id and user.is_active


@pytest.mark.asyncio
async def test_a_read_transaction_is_released_and_the_session_stays_usable(db_session, test_user):
    await db_session.execute(select(User.id).where(User.id == test_user.id))
    assert db_session.in_transaction()

    await release_read_transaction(db_session)

    assert not db_session.in_transaction()
    assert (await db_session.execute(text("select 1"))).scalar() == 1


@pytest.mark.asyncio
async def test_pending_changes_are_left_for_the_caller(db_session, test_user):
    user = (await db_session.execute(select(User).where(User.id == test_user.id))).scalar_one()
    user.display_name = "changed-not-committed"

    await release_read_transaction(db_session)

    assert db_session.in_transaction() and user in db_session.dirty
    await db_session.rollback()


@pytest.mark.asyncio
async def test_release_without_a_transaction_is_a_no_op(db_session):
    await db_session.rollback()
    await release_read_transaction(db_session)
    assert not db_session.in_transaction()


@pytest.mark.asyncio
async def test_flushed_writes_are_not_committed_by_the_release(db_session, test_user):
    user_id = test_user.id
    user = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    user.display_name = "flushed-not-committed"
    await db_session.flush()
    assert not db_session.dirty

    await release_read_transaction(db_session)

    assert db_session.in_transaction()
    await db_session.rollback()
    db_session.expunge_all()
    reloaded = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert reloaded.display_name != "flushed-not-committed"
    assert not db_session.info.get("wrote_in_transaction")


@pytest.mark.asyncio
async def test_a_slow_upstream_does_not_hold_a_connection(db_session, test_user, monkeypatch):
    """Sixty readers waiting on one uncached item once left no connection for anybody else."""
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=None))
    await db_session.execute(select(User.id).where(User.id == test_user.id))
    held = []

    async def upstream() -> dict:
        held.append(db_session.in_transaction())
        return {"ok": True}

    result = await APICacheService(db_session).get_or_fetch("t:release", "newsapi", upstream, cost=0)

    assert held == [False]
    assert result.data == {"ok": True}
    stored = select(APICacheEntry.data).where(APICacheEntry.cache_key == "t:release")
    assert (await db_session.execute(stored)).scalar_one() == '{"ok": true}'


@pytest.mark.asyncio
async def test_an_abandoned_transaction_is_ended_by_postgres(db_session):
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL setting")
    await engine.dispose(close=False)  # connections another test opened belong to its event loop
    async with engine.connect() as conn:
        assert (await conn.execute(text("show idle_in_transaction_session_timeout"))).scalar() == "5min"
    await engine.dispose()
