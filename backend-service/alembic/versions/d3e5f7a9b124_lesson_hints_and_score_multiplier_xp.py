"""Lesson hints are recorded per question; Score Multiplier now scales XP.

Revision ID: d3e5f7a9b124
Revises: a7c3e9d2b4f1
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d3e5f7a9b124"
down_revision = "a7c3e9d2b4f1"
branch_labels = None
depends_on = None

_OLD = "Double the final score for this game"
_NEW = "Double the XP of this game"


def upgrade():
    op.add_column(
        "lesson_attempts",
        sa.Column(
            "hinted_question_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    # Only rows still carrying the seeded text: an admin's own wording stays.
    op.execute(
        sa.text(
            "UPDATE shop_items SET description = :new "
            "WHERE item_type = 'score_multiplier' AND description = :old"
        ).bindparams(new=_NEW, old=_OLD)
    )


def downgrade():
    op.execute(
        sa.text(
            "UPDATE shop_items SET description = :old "
            "WHERE item_type = 'score_multiplier' AND description = :new"
        ).bindparams(new=_NEW, old=_OLD)
    )
    op.drop_column("lesson_attempts", "hinted_question_ids")
