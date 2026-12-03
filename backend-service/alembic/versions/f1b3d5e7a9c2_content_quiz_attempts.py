"""content_quiz_attempts: News/Book quizzes graded on the server

Revision ID: f1b3d5e7a9c2
Revises: e5a7c9b1d3f2
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f1b3d5e7a9c2"
down_revision: str | None = "e5a7c9b1d3f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_quiz_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("quiz_key", sa.String(200), nullable=False),
        sa.Column("answers", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("xp_awarded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "quiz_key", name="uq_content_quiz_attempt"),
    )
    op.create_index("ix_content_quiz_attempts_user_id", "content_quiz_attempts", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_content_quiz_attempts_user_id", table_name="content_quiz_attempts")
    op.drop_table("content_quiz_attempts")
