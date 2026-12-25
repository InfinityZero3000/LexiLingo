"""user_devices and refresh_tokens belong to a user: remove orphans, add the foreign keys

Revision ID: d6a8c0e2f4b7
Revises: e7a9c1d3f5b7
Create Date: 2026-12-25

add_rbac_system creates these keys, but production was built from the models, which did not declare
them. There, any delete that skipped permanently_delete_user left rows behind: load-test cleanups had
left 2,987 devices of accounts that no longer exist.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d6a8c0e2f4b7"
down_revision: str | None = "e7a9c1d3f5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("user_devices", "refresh_tokens")


def _missing() -> list[str]:
    inspector = sa.inspect(op.get_bind())
    return [
        table
        for table in _TABLES
        if not any(fk["constrained_columns"] == ["user_id"] for fk in inspector.get_foreign_keys(table))
    ]


def upgrade() -> None:
    for table in _missing():
        op.execute(f"DELETE FROM {table} t WHERE NOT EXISTS (SELECT 1 FROM users u WHERE u.id = t.user_id)")
        op.create_foreign_key(f"fk_{table}_user_id", table, "users", ["user_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    """The previous revision already has these keys wherever the migrations built the database."""
