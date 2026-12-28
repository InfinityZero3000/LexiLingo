"""Exam item exposures, the stored exam cooldown, retention indexes and the ledger's learner day

Expand-only. The UPDATE touches only award rows older than `learner_day`, which nothing writes to.

Revision ID: b7d1f3a5c9e2
Revises: c4e8a1b3d5f7
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import GUID, TZDateTime
from app.core.migration_ops import create_index_concurrently, drop_index_concurrently

revision: str = "b7d1f3a5c9e2"
down_revision: str | None = "c4e8a1b3d5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = (
    ("ix_learner_errors_created_at", "learner_errors", "created_at"),
    ("ix_notifications_created_at", "notifications", "created_at"),
    ("ix_lesson_attempts_started_at", "lesson_attempts", "started_at"),
)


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
    # Before learner_time.CUTOVER every learner's day was the UTC date.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL TIME ZONE 'UTC'")  # the cast reads the session zone when the column has one
    op.execute("UPDATE xp_transactions SET learner_day = date(created_at) WHERE learner_day IS NULL")
    for name, table, column in INDEXES:
        create_index_concurrently(name, table, [column])


def downgrade() -> None:
    for name, table, _column in reversed(INDEXES):
        drop_index_concurrently(name, table)
    op.drop_table("exam_item_exposures")
    op.drop_column("level_exam_attempts", "retry_at")
