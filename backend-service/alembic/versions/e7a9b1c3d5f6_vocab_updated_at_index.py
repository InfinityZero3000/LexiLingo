"""Index vocabulary_items (updated_at, id) for the enrichment sweep's keyset cursor

The sweep paged with ORDER BY updated_at, id OFFSET n and sorted the whole table to disk
on every page. Built CONCURRENTLY on Postgres so learners can keep saving words. Expand-only.

Revision ID: e7a9b1c3d5f6
Revises: d6f8a0b2c4e5
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.migration_ops import create_index_concurrently, drop_index_concurrently

revision: str = "e7a9b1c3d5f6"
down_revision: str | None = "d6f8a0b2c4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_vocabulary_items_updated_at_id"


def upgrade() -> None:
    create_index_concurrently(INDEX, "vocabulary_items", ["updated_at", "id"])


def downgrade() -> None:
    drop_index_concurrently(INDEX, "vocabulary_items")
