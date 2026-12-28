"""drop user_reminder_preferences.timezone, add grammar_items.order_index

The zone lives on users.timezone. The old column stayed NOT NULL with no default on a database first built
by create_all, so creating a preference failed there; its values were copied on 2026-12-28.

Revision ID: c8e0a2b4d6f9
Revises: a6c8e0f2b4d7
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e0a2b4d6f9"
down_revision: str | None = "a6c8e0f2b4d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONTRACT_AFTER = "#1313"


def upgrade() -> None:
    # A database first built by create_all after #1313 never had it.
    op.execute("ALTER TABLE user_reminder_preferences DROP COLUMN IF EXISTS timezone")
    op.add_column("grammar_items", sa.Column("order_index", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("grammar_items", "order_index")
    op.add_column(
        "user_reminder_preferences",
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Ho_Chi_Minh"),
    )
