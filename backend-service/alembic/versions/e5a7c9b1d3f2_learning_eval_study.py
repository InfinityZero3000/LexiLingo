"""learning_eval_study: consent, concept assignment and Pre/Post sittings

Revision ID: e5a7c9b1d3f2
Revises: c2d4e6f8a013
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5a7c9b1d3f2"
down_revision: str | None = "c2d4e6f8a013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learning_eval_enrollments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("consent_version", sa.String(20), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawal_scope", sa.String(10), nullable=True),
        sa.Column("withdrawn_phase", sa.String(20), nullable=True),
        sa.Column("assignment", postgresql.JSONB(), nullable=True),
        sa.Column("assignment_seed", sa.Integer(), nullable=True),
        sa.Column("assignment_procedure", sa.String(64), nullable=True),
        sa.Column("assignment_inputs", postgresql.JSONB(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("item_bank_version", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="consented"),
        sa.UniqueConstraint("user_id", name="uq_learning_eval_enrollments_user"),
        sa.CheckConstraint(
            "status IN ('consented', 'pre_done', 'post_done', 'withdrawn', 'void')",
            name="ck_learning_eval_enrollments_status",
        ),
        sa.CheckConstraint(
            "withdrawal_scope IS NULL OR withdrawal_scope IN ('stop', 'delete')",
            name="ck_learning_eval_enrollments_withdrawal_scope",
        ),
    )
    op.create_table(
        "learning_eval_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("form", sa.String(4), nullable=False),
        sa.Column("question_ids", postgresql.JSONB(), nullable=False),
        sa.Column("form_hash", sa.String(64), nullable=False),
        sa.Column("items_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("answers", postgresql.JSONB(), nullable=True),
        sa.Column("item_scores", postgresql.JSONB(), nullable=True),
        sa.Column("score_pct", sa.Float(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="in_progress"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("days_since_pre", sa.Float(), nullable=True),
        sa.Column("late", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("user_id", "form", name="uq_learning_eval_attempts_user_form"),
        sa.CheckConstraint("form IN ('pre', 'post')", name="ck_learning_eval_attempts_form"),
        sa.CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired')",
            name="ck_learning_eval_attempts_status",
        ),
    )
    op.create_index(
        "ix_learning_eval_attempts_submitted",
        "learning_eval_attempts",
        ["form", "submitted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_learning_eval_attempts_submitted", table_name="learning_eval_attempts")
    op.drop_table("learning_eval_attempts")
    op.drop_table("learning_eval_enrollments")
