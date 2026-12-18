"""Record where a saved word came from.

Revision ID: add_vocab_source_type
Revises: backfill_basic_words
"""

import sqlalchemy as sa
from alembic import op

revision = "add_vocab_source_type"
down_revision = "backfill_basic_words"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_vocabulary", sa.Column("source_type", sa.String(30), nullable=True))
    # Quick-save used to keep the source only inside notes, as "source:<type>".
    op.execute(
        "UPDATE user_vocabulary SET source_type = substring(notes from 'source:([a-z_]{1,30})') "
        "WHERE notes LIKE '%source:%'"
    )


def downgrade() -> None:
    op.drop_column("user_vocabulary", "source_type")
