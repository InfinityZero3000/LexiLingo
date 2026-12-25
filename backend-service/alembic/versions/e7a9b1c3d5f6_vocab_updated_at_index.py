"""Index vocabulary_items (updated_at, id) for the enrichment sweep's keyset cursor

The sweep paged with ORDER BY updated_at, id OFFSET n and sorted the whole table to disk
on every page. Built CONCURRENTLY on Postgres so learners can keep saving words. Expand-only.

Revision ID: e7a9b1c3d5f6
Revises: d6f8a0b2c4e5
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e7a9b1c3d5f6"
down_revision: str | None = "d6f8a0b2c4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_vocabulary_items_updated_at_id"


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # CONCURRENTLY cannot run inside a transaction; a failed build leaves an INVALID index,
        # which IF NOT EXISTS would keep, so drop that first.
        with op.get_context().autocommit_block():
            op.execute(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                f"WHERE c.relname = '{INDEX}' AND NOT i.indisvalid) THEN EXECUTE 'DROP INDEX {INDEX}'; END IF; END $$"
            )
            op.create_index(
                INDEX, "vocabulary_items", ["updated_at", "id"],
                postgresql_concurrently=True, if_not_exists=True,
            )
    else:
        op.create_index(INDEX, "vocabulary_items", ["updated_at", "id"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index(INDEX, table_name="vocabulary_items", if_exists=True)
