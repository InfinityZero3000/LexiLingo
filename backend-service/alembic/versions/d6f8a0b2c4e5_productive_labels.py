"""productive_label_items, productive_labels and their permissions

Blind human labels for the shadow writing grader. Expand-only; permissions are seeded idempotently.

Revision ID: d6f8a0b2c4e5
Revises: c5f7a9b1d3e8
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.db_types import GUID, PortableJSON, TZDateTime
from app.services.permission_seed import seed_permissions

revision: str = "d6f8a0b2c4e5"
down_revision: str | None = "c5f7a9b1d3e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy: a later catalog change must not rewrite what this migration did.
CATALOG = {"productive_labels": ["rate", "read"]}
CRITERIA = ("task_fulfilment", "coherence", "grammar", "vocabulary")


def upgrade() -> None:
    op.create_table(
        "productive_label_items",
        sa.Column("id", GUID(), primary_key=True),
        sa.Column(
            "question_attempt_id", GUID(), sa.ForeignKey("question_attempts.id", ondelete="SET NULL"),
            nullable=True, unique=True,
        ),
        sa.Column("user_id", GUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("split", sa.String(12), nullable=False),
        sa.Column("cefr", sa.String(2), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("answer_text", sa.Text(), nullable=True),
        sa.Column("answered_at", TZDateTime(), nullable=False),
        sa.Column("grade", PortableJSON(), nullable=False),
        sa.Column("created_at", TZDateTime(), nullable=False),
        sa.CheckConstraint("split IN ('calibration', 'holdout')", name="ck_productive_label_items_split"),
    )
    op.create_index("ix_productive_label_items_user_id", "productive_label_items", ["user_id"])
    op.create_table(
        "productive_labels",
        sa.Column("id", GUID(), primary_key=True),
        sa.Column("item_id", GUID(), sa.ForeignKey("productive_label_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rater_id", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *(sa.Column(c, sa.SmallInteger(), nullable=True) for c in CRITERIA),
        sa.Column("unratable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", TZDateTime(), nullable=False),
        sa.UniqueConstraint("item_id", "rater_id", name="uq_productive_labels_item_rater"),
        *(
            sa.CheckConstraint(f"{c} IS NULL OR {c} BETWEEN 0 AND 3", name=f"ck_productive_labels_{c}_range")
            for c in CRITERIA
        ),
        sa.CheckConstraint(
            "unratable OR (task_fulfilment IS NOT NULL AND coherence IS NOT NULL "
            "AND grammar IS NOT NULL AND vocabulary IS NOT NULL)",
            name="ck_productive_labels_complete",
        ),
    )
    op.create_index("ix_productive_labels_item_id", "productive_labels", ["item_id"])
    seed_permissions(op.get_bind(), CATALOG)


def downgrade() -> None:
    # Permissions may have been edited by operators since; leave them in place.
    op.drop_index("ix_productive_labels_item_id", table_name="productive_labels")
    op.drop_table("productive_labels")
    op.drop_index("ix_productive_label_items_user_id", table_name="productive_label_items")
    op.drop_table("productive_label_items")
