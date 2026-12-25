"""Alembic helpers for index builds that must not lock a live table. Imports nothing from the app."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

# Long enough for a build that waits on older transactions; bounded so an idle-in-transaction
# session fails the migration (and auto-deploy rolls back) instead of hanging it forever.
BUILD_LOCK_TIMEOUT = "15min"
BUILD_STATEMENT_TIMEOUT = "60min"


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextmanager
def _build_timeouts(conn: Connection, lock_timeout: str, statement_timeout: str) -> Iterator[None]:
    """CONCURRENTLY waits for every older transaction; env.py's 5 s lock_timeout would abort it half-built."""
    wanted = {"lock_timeout": lock_timeout, "statement_timeout": statement_timeout}
    previous = {name: conn.execute(sa.text(f"SHOW {name}")).scalar() for name in wanted}
    for name, value in wanted.items():
        conn.execute(sa.text("SELECT set_config(:n, :v, false)"), {"n": name, "v": value})
    try:
        yield
    finally:
        for name, value in previous.items():
            conn.execute(sa.text("SELECT set_config(:n, :v, false)"), {"n": name, "v": value})


def invalid_index_exists(conn: Connection, name: str) -> bool:
    """A failed CONCURRENTLY build leaves an INVALID index that IF NOT EXISTS would keep."""
    return bool(
        conn.execute(
            sa.text(
                "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = :n AND c.relnamespace = current_schema()::regnamespace AND NOT i.indisvalid"
            ),
            {"n": name},
        ).first()
    )


def create_index_concurrently(
    name: str,
    table: str,
    columns: Sequence[Any],
    *,
    lock_timeout: str = BUILD_LOCK_TIMEOUT,
    statement_timeout: str = BUILD_STATEMENT_TIMEOUT,
    **kw: Any,
) -> None:
    """CREATE INDEX CONCURRENTLY IF NOT EXISTS on Postgres, replacing an INVALID leftover; plain elsewhere."""
    if op.get_bind().dialect.name != "postgresql":
        op.create_index(name, table, list(columns), if_not_exists=True, **kw)
        return
    with op.get_context().autocommit_block():
        conn = op.get_bind()
        with _build_timeouts(conn, lock_timeout, statement_timeout):
            if invalid_index_exists(conn, name):
                op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_quote(name)}")
            op.create_index(name, table, list(columns), postgresql_concurrently=True, if_not_exists=True, **kw)


def drop_index_concurrently(
    name: str,
    table: str,
    *,
    lock_timeout: str = BUILD_LOCK_TIMEOUT,
    statement_timeout: str = BUILD_STATEMENT_TIMEOUT,
) -> None:
    """DROP INDEX CONCURRENTLY IF EXISTS on Postgres; plain elsewhere."""
    if op.get_bind().dialect.name != "postgresql":
        op.drop_index(name, table_name=table, if_exists=True)
        return
    with op.get_context().autocommit_block():
        with _build_timeouts(op.get_bind(), lock_timeout, statement_timeout):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_quote(name)}")
