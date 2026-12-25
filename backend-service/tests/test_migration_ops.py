"""Concurrent index helpers: replace an INVALID leftover, keep the session's timeouts."""

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.core import migration_ops

TABLE = "migration_ops_probe"
INDEX = "ix_migration_ops_probe_v"


def _run(sync_conn, fn, *args):
    """Like env.py: a session with lock_timeout set, the migration inside begin_transaction()."""
    ctx = MigrationContext.configure(sync_conn, opts={"transaction_per_migration": True})
    with Operations.context(ctx), ctx.begin_transaction(_per_migration=True):
        fn(*args)
    state = _state(sync_conn)
    sync_conn.commit()
    return state


def _state(sync_conn) -> dict:
    row = sync_conn.execute(
        text(
            "SELECT i.indisvalid, i.indisunique FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
            "WHERE c.relname = :n"
        ),
        {"n": INDEX},
    ).first()
    timeouts = {n: sync_conn.execute(text(f"SHOW {n}")).scalar() for n in ("lock_timeout", "statement_timeout")}
    return {"index": None if row is None else tuple(row), **timeouts}


@pytest.mark.asyncio
async def test_create_replaces_invalid_index_and_restores_timeouts(db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("CONCURRENTLY is Postgres-only")
    async with db_engine.connect() as setup:
        await setup.execution_options(isolation_level="AUTOCOMMIT")
        await setup.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))
        await setup.execute(text(f"CREATE TABLE {TABLE} (v int)"))
        await setup.execute(text(f"INSERT INTO {TABLE} VALUES (1), (1)"))
        # A unique build over duplicates fails half-way and leaves an INVALID index behind.
        with pytest.raises(Exception):
            await setup.execute(text(f"CREATE UNIQUE INDEX CONCURRENTLY {INDEX} ON {TABLE} (v)"))
    try:
        async with db_engine.connect() as conn:
            await conn.execute(text("SET lock_timeout = '5s'"))
            await conn.execute(text("SET statement_timeout = '7s'"))
            await conn.commit()
            assert (await conn.run_sync(_state))["index"] == (False, True)
            assert await conn.run_sync(migration_ops.invalid_index_exists, INDEX)
            await conn.commit()

            after = await conn.run_sync(_run, migration_ops.create_index_concurrently, INDEX, TABLE, ["v"])
            assert after == {"index": (True, False), "lock_timeout": "5s", "statement_timeout": "7s"}

            await conn.run_sync(_run, migration_ops.drop_index_concurrently, INDEX, TABLE)
            gone = await conn.run_sync(_run, migration_ops.drop_index_concurrently, INDEX, TABLE)
            assert gone == {"index": None, "lock_timeout": "5s", "statement_timeout": "7s"}
            await conn.commit()
    finally:
        async with db_engine.connect() as cleanup:
            await cleanup.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))
            await cleanup.commit()


def _inside_build(sync_conn) -> dict:
    with migration_ops._build_timeouts(
        sync_conn, migration_ops.BUILD_LOCK_TIMEOUT, migration_ops.BUILD_STATEMENT_TIMEOUT
    ):
        inside = _state(sync_conn)
    return {"inside": inside, "after": _state(sync_conn)}


@pytest.mark.asyncio
async def test_build_timeouts_are_bounded_then_restored(db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("Postgres settings")
    async with db_engine.connect() as conn:
        await conn.execute(text("SET lock_timeout = '5s'"))
        await conn.execute(text("SET statement_timeout = '0'"))
        seen = await conn.run_sync(_inside_build)
        await conn.rollback()
    # Bounded, never 0: an idle-in-transaction session must fail the deploy, not hang it.
    assert (seen["inside"]["lock_timeout"], seen["inside"]["statement_timeout"]) == ("15min", "1h")
    assert (seen["after"]["lock_timeout"], seen["after"]["statement_timeout"]) == ("5s", "0")
