"""Keep one resumable attempt per learner and lesson."""

import sqlalchemy as sa

from alembic import op

revision = "d72e819bc3a4"
down_revision = "c0a1b2c3d4e5"
branch_labels = None
depends_on = None

INDEX = "uq_lesson_attempts_active"


def upgrade() -> None:
    # Prevent starts between reconciliation and index creation. Readers can continue.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("LOCK TABLE lesson_attempts IN SHARE ROW EXCLUSIVE MODE")
    # Keep the newest playable attempt, breaking timestamp ties deterministically.
    # Retain all answers and history. Closing a duplicate grants no rewards.
    op.execute("""
        WITH ranked AS (
            SELECT id, row_number() OVER (
                PARTITION BY user_id, lesson_id
                ORDER BY CASE WHEN lives_remaining > 0 THEN 0 ELSE 1 END,
                         started_at DESC, id DESC
            ) AS position
            FROM lesson_attempts WHERE finished_at IS NULL
        )
        UPDATE lesson_attempts SET finished_at = started_at, passed = FALSE
        WHERE id IN (SELECT id FROM ranked WHERE position > 1)
    """)
    active = sa.text("finished_at IS NULL")
    op.create_index(
        INDEX, "lesson_attempts", ["user_id", "lesson_id"], unique=True,
        postgresql_where=active, sqlite_where=active, if_not_exists=True,
    )


def downgrade() -> None:
    # Reopening duplicate sessions would invalidate subsequent learner progress.
    op.drop_index(INDEX, table_name="lesson_attempts")
