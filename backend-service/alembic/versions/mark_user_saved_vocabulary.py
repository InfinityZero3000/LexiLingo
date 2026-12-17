"""Keep words that learners added out of other learners' suggestions.

Revision ID: mark_user_words
Revises: add_vocab_source_type
"""

from alembic import op

revision = "mark_user_words"
down_revision = "add_vocab_source_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Saved words had no marker. They have no tags, course or review, and their
    # author saved them as they were created (unlike an admin's own additions).
    op.execute(
        "UPDATE vocabulary_items v SET content_status = 'user' "
        "WHERE v.content_status = 'unverified' AND v.cefr_source = 'unverified' "
        "AND v.course_id IS NULL AND v.lesson_id IS NULL "
        "AND (v.tags IS NULL OR v.tags::text IN ('null', '{}', '[]')) "
        "AND v.created_at >= '2026-07-01' "
        "AND EXISTS (SELECT 1 FROM user_vocabulary u WHERE u.vocabulary_id = v.id "
        "AND u.added_at BETWEEN v.created_at - INTERVAL '5 minutes' "
        "AND v.created_at + INTERVAL '5 minutes')"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE vocabulary_items SET content_status = 'unverified' "
        "WHERE content_status = 'user'"
    )
