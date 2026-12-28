"""ai_answer_reports and its permissions

Expand-only; permissions are seeded idempotently.

Revision ID: e2a4c6d8f0b1
Revises: b7d1f3a5c9e2
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import GUID, TZDateTime
from app.services.permission_seed import seed_permissions

revision: str = "e2a4c6d8f0b1"
down_revision: str | None = "b7d1f3a5c9e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy: a later catalog change must not rewrite what this migration did.
CATALOG = {"ai_reports": ["read", "update"]}


def upgrade() -> None:
    op.create_table(
        "ai_answer_reports",
        sa.Column("id", GUID(), primary_key=True),
        sa.Column("user_id", GUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("message_id", sa.String(128), nullable=False),
        sa.Column("question", sa.Text(), nullable=False, server_default=""),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("reviewed_by", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", TZDateTime(), nullable=True),
        sa.Column("created_at", TZDateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "source", "message_id", name="uq_ai_answer_reports_message"),
        sa.CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="ck_ai_answer_reports_status"),
    )
    op.create_index("ix_ai_answer_reports_status_created", "ai_answer_reports", ["status", "created_at"])
    seed_permissions(op.get_bind(), CATALOG)


def downgrade() -> None:
    # Permissions may have been edited by operators since; leave them in place.
    op.drop_index("ix_ai_answer_reports_status_created", table_name="ai_answer_reports")
    op.drop_table("ai_answer_reports")
