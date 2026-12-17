"""create kg_prerequisite_edges

Admin-reviewed prerequisite_of edges. ai-service merges the approved ones in memory.

Revision ID: e3f5a7b9c102
Revises: f7a8b9c0d1e2
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import GUID, TZDateTime

revision: str = "e3f5a7b9c102"
down_revision: str | None = "f7a8b9c0d1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kg_prerequisite_edges",
        sa.Column("id", GUID(), primary_key=True),
        sa.Column("prerequisite_id", sa.String(255), nullable=False),
        sa.Column("dependent_id", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="proposed"),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("proposed_by", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_by", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", TZDateTime(), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("created_at", TZDateTime(), nullable=False),
        sa.Column("updated_at", TZDateTime(), nullable=False),
        sa.UniqueConstraint("prerequisite_id", "dependent_id", name="uq_kg_prerequisite_edges_pair"),
        sa.CheckConstraint("prerequisite_id <> dependent_id", name="ck_kg_prerequisite_edges_no_self_loop"),
        sa.CheckConstraint(
            "status IN ('proposed', 'approved', 'rejected', 'retired')",
            name="ck_kg_prerequisite_edges_status",
        ),
    )
    op.create_index("ix_kg_prerequisite_edges_status", "kg_prerequisite_edges", ["status"])


def downgrade() -> None:
    op.drop_index("ix_kg_prerequisite_edges_status", table_name="kg_prerequisite_edges")
    op.drop_table("kg_prerequisite_edges")
