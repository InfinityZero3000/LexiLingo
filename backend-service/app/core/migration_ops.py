"""Alembic helpers for index builds that must not lock a live table. Imports nothing from the app."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

_TIMEOUTS = ("lock_timeout", "statement_timeout")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextmanager
def _timeouts_off(conn: Connection) -> Iterator[None]:
    """CONCURRENTLY waits for every older transaction; env.py's 5 s lock_timeout would abort it half-built."""
    previous = {name: conn.execute(sa.text(f"SHOW {name}")).scalar() for name in _TIMEOUTS}
    for name in _TIMEOUTS:
        conn.execute(sa.text("SELECT set_config(:n, '0', false)"), {"n": name})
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


def create_index_concurrently(name: str, table: str, columns: Sequence[Any], **kw: Any) -> None:
    """CREATE INDEX CONCURRENTLY IF NOT EXISTS on Postgres, replacing an INVALID leftover; plain elsewhere."""
    if op.get_bind().dialect.name != "postgresql":
        op.create_index(name, table, list(columns), if_not_exists=True, **kw)
        return
    with op.get_context().autocommit_block():
        conn = op.get_bind()
        with _timeouts_off(conn):
            if invalid_index_exists(conn, name):
                op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_quote(name)}")
            op.create_index(name, table, list(columns), postgresql_concurrently=True, if_not_exists=True, **kw)


def drop_index_concurrently(name: str, table: str) -> None:
    """DROP INDEX CONCURRENTLY IF EXISTS on Postgres; plain elsewhere."""
    if op.get_bind().dialect.name != "postgresql":
        op.drop_index(name, table_name=table, if_exists=True)
        return
    with op.get_context().autocommit_block():
        with _timeouts_off(op.get_bind()):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_quote(name)}")
