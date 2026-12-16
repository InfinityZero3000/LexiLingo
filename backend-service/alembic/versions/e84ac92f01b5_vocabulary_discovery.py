"""Track vocabulary provenance, feedback and durable UTC daily selections."""

import sqlalchemy as sa

from alembic import op

revision = "e84ac92f01b5"
down_revision = "d72e819bc3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("vocabulary_items", sa.Column("normalized_word", sa.String(255), nullable=False, server_default=""))
    op.add_column("vocabulary_items", sa.Column("cefr_source", sa.String(30), nullable=False, server_default="unverified"))
    op.add_column("vocabulary_items", sa.Column("content_status", sa.String(20), nullable=False, server_default="unverified"))
    op.add_column("vocabulary_items", sa.Column("is_basic", sa.Boolean(), nullable=False, server_default=sa.false()))
    # Never infer trust from a CEFR match. A reviewed backfill supplies provenance.
    op.execute("UPDATE vocabulary_items SET normalized_word = lower(trim(regexp_replace(word, '\\s+', ' ', 'g')))")
    op.create_index("ix_vocab_discovery", "vocabulary_items", ["content_status", "is_basic", "difficulty_level", sa.text("usage_frequency DESC"), "normalized_word", "id"])
    op.create_index("ix_vocab_normalized_word", "vocabulary_items", ["normalized_word", "id"])
    op.create_table(
        "vocabulary_feedback",
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("vocabulary_id", sa.UUID(), sa.ForeignKey("vocabulary_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("action IN ('known', 'skip')", name="ck_vocabulary_feedback_action"),
    )
    op.create_table(
        "vocabulary_daily_words",
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("utc_date", sa.Date(), primary_key=True),
        sa.Column("vocabulary_id", sa.UUID(), sa.ForeignKey("vocabulary_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("push_claimed_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("vocabulary_daily_words")
    op.drop_table("vocabulary_feedback")
    op.drop_index("ix_vocab_normalized_word", table_name="vocabulary_items")
    op.drop_index("ix_vocab_discovery", table_name="vocabulary_items")
    for column in ("is_basic", "content_status", "cefr_source", "normalized_word"):
        op.drop_column("vocabulary_items", column)
