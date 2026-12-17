"""Flag function words: is_basic was added without a backfill.

Revision ID: backfill_basic_words
Revises: add_shop_bundle_items
"""

import sqlalchemy as sa
from alembic import op

from app.models.vocabulary import BASIC_DISCOVERY_WORDS

revision = "backfill_basic_words"
down_revision = "add_shop_bundle_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE vocabulary_items SET normalized_word = lower(trim(regexp_replace(word, '\\s+', ' ', 'g'))) "
        "WHERE normalized_word = ''"
    )
    op.execute(
        sa.text("UPDATE vocabulary_items SET is_basic = true WHERE NOT is_basic AND normalized_word IN :words")
        .bindparams(sa.bindparam("words", sorted(BASIC_DISCOVERY_WORDS), expanding=True, literal_execute=True))
    )


def downgrade() -> None:
    # Data only; the column goes with the revision that added it.
    pass
