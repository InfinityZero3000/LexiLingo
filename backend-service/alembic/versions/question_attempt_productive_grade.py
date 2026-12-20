"""Store the server's rubric grade of a written lesson answer.

Revision ID: qa_productive_grade
Revises: mark_user_words
"""

import sqlalchemy as sa
from alembic import op

revision = "qa_productive_grade"
down_revision = "mark_user_words"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("question_attempts", sa.Column("productive_grade", sa.JSON(), nullable=True))
    op.add_column(
        "question_attempts",
        sa.Column("productive_graded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "question_attempts",
        sa.Column("productive_grade_consumed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("question_attempts", "productive_grade_consumed_at")
    op.drop_column("question_attempts", "productive_graded_at")
    op.drop_column("question_attempts", "productive_grade")
