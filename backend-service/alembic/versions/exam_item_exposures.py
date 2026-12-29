"""Exam item exposures and the stored exam cooldown

Revision ID: d2f4b6a8c0e1
Revises: c4e8a1b3d5f7
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import GUID, TZDateTime

revision: str = "d2f4b6a8c0e1"
down_revision: str | None = "c4e8a1b3d5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("level_exam_attempts", sa.Column("retry_at", TZDateTime(), nullable=True))
    op.create_table(
        "exam_item_exposures",
        sa.Column("attempt_id", GUID(), sa.ForeignKey("level_exam_attempts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question_id", GUID(), sa.ForeignKey("question_bank.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", GUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("shown_at", TZDateTime(), nullable=False),
        sa.Column("answered", sa.Boolean(), nullable=True),
        sa.Column("correct", sa.Boolean(), nullable=True),
        sa.PrimaryKeyConstraint("attempt_id", "question_id"),
    )
    op.create_index("ix_exam_item_exposures_question_shown", "exam_item_exposures", ["question_id", "shown_at"])
    op.create_index("ix_exam_item_exposures_user", "exam_item_exposures", ["user_id"])


def downgrade() -> None:
    op.drop_table("exam_item_exposures")
    op.drop_column("level_exam_attempts", "retry_at")
