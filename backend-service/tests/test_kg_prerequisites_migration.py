"""The two KG-review migrations: one head, table + permissions up, table gone down.

Runs in its own database, like test_migration_chain_matches_models: conftest builds the shared
test schema once per run with create_all, and a migrated schema left there (with its foreign
keys) broke unrelated tests that ran afterwards.
"""
import os
import subprocess
import sys
from pathlib import Path

import asyncpg
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TABLE_REV, PERMS_REV, PARENT = "e3f5a7b9c102", "f4a6b8c0d213", "f7a8b9c0d1e2"


def _alembic(*args: str, url: str = TEST_DATABASE_URL) -> str:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_alembic_has_a_single_head_and_it_chains_from_the_old_one():
    scripts = ScriptDirectory(str(BACKEND_ROOT / "alembic"))
    head, = scripts.get_heads()
    assert scripts.get_revision(TABLE_REV).down_revision == PARENT
    assert scripts.get_revision(PERMS_REV).down_revision == TABLE_REV
    assert PERMS_REV in {rev.revision for rev in scripts.walk_revisions(head=head)}


async def test_upgrade_creates_table_and_permissions_and_downgrade_drops_the_table():
    url = make_url(TEST_DATABASE_URL)
    name = url.database.removesuffix("_test") + "_kgmig_test"
    own = url.set(database=name).render_as_string(hide_password=False)
    admin = await asyncpg.connect(url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False))
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{name}"')
        _alembic("upgrade", "head", url=own)
        conn = await asyncpg.connect(make_url(own).set(drivername="postgresql").render_as_string(hide_password=False))
        try:
            assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is not None
            slugs = {r["slug"] for r in await conn.fetch("SELECT slug FROM permissions WHERE resource = 'knowledge_graph'")}
            assert slugs == {"knowledge_graph:read", "knowledge_graph:create", "knowledge_graph:update"}
            granted = await conn.fetchval(
                "SELECT count(*) FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE r.slug = 'admin' AND p.resource = 'knowledge_graph'"
            )
            assert granted == 3
            _alembic("downgrade", PARENT, url=own)
            assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is None
            _alembic("upgrade", "head", url=own)
            assert await conn.fetchval("SELECT to_regclass('public.kg_prerequisite_edges')") is not None
        finally:
            await conn.close()
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()
