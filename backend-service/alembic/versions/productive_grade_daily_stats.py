"""Daily rollup for shadow grading and an index for its 180-day prune.

Revision ID: pg_daily_stats
Revises: qa_productive_grade
"""

import sqlalchemy as sa
from alembic import op

revision = "pg_daily_stats"
down_revision = "qa_productive_grade"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "productive_grade_daily_stats",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("skill", sa.String(16), primary_key=True),
        sa.Column("cefr", sa.String(2), primary_key=True),
        sa.Column("outcome", sa.String(32), primary_key=True),
        sa.Column("n", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("score_sum", sa.Float(), nullable=False, server_default="0"),
        sa.Column("latency_ms_sum", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_question_attempts_productive_graded_at",
        "question_attempts",
        ["productive_graded_at"],
        postgresql_where=sa.text("productive_graded_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_question_attempts_productive_graded_at", table_name="question_attempts")
    op.drop_table("productive_grade_daily_stats")
