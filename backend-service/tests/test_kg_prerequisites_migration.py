"""The two KG-review migrations: one head, table + permissions up, table gone down.

Runs on the test database itself (the test role cannot create databases); conftest rebuilds
the schema before every test, so leaving it migrated is harmless.
"""
import os
import subprocess
import sys
from pathlib import Path

import asyncpg
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TABLE_REV, PERMS_REV, PARENT = "e3f5a7b9c102", "f4a6b8c0d213", "d1e2f3a4b5c6"


def _alembic(*args: str) -> str:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL},
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_alembic_has_a_single_head_and_it_chains_from_the_old_one():
    assert _alembic("heads").strip().splitlines() == [f"{PERMS_REV} (head)"]
    history = _alembic("history", "-r", f"{PARENT}:{PERMS_REV}")
    assert TABLE_REV in history and PERMS_REV in history


async def test_upgrade_creates_table_and_permissions_and_downgrade_drops_the_table():
    dsn = make_url(TEST_DATABASE_URL).set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        await conn.execute("CREATE SCHEMA public")
        _alembic("upgrade", "head")
        assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is not None
        slugs = {r["slug"] for r in await conn.fetch("SELECT slug FROM permissions WHERE resource = 'knowledge_graph'")}
        assert slugs == {"knowledge_graph:read", "knowledge_graph:create", "knowledge_graph:update"}
        granted = await conn.fetchval(
            "SELECT count(*) FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
            "JOIN permissions p ON p.id = rp.permission_id WHERE r.slug = 'admin' AND p.resource = 'knowledge_graph'"
        )
        assert granted == 3
        _alembic("downgrade", PARENT)
        assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is None
        _alembic("upgrade", "head")
        assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is not None
    finally:
        await conn.close()
