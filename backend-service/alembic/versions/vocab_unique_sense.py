"""vocabulary_items: one card per (lower(word), part of speech) and per (word, sense)

Revision ID: vocab_unique_sense
Revises: leaderboard_cohorts
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# Frozen copy of app.models.vocabulary.SENSE_INDEX_WHERE as of this revision.
SENSE_INDEX_WHERE = (
    "btrim(definition) <> '' "
    "AND definition NOT LIKE 'A user-saved word:%' "
    "AND definition NOT LIKE 'Seeded from crawled lesson context%'"
)

revision: str = "vocab_unique_sense"
down_revision: str | None = "leaderboard_cohorts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = {
    "uq_vocab_lower_word_pos": (
        "SELECT lower(word) AS w, count(*) AS n FROM vocabulary_items "
        "GROUP BY lower(word), part_of_speech HAVING count(*) > 1 LIMIT 10"
    ),
    "uq_vocab_word_sense": (
        "SELECT lower(word) AS w, count(*) AS n FROM vocabulary_items "
        f"WHERE {SENSE_INDEX_WHERE} "
        "GROUP BY lower(word), md5(lower(btrim(definition))) HAVING count(*) > 1 LIMIT 10"
    ),
}


def upgrade() -> None:
    bind = op.get_bind()
    for name, query in CHECKS.items():
        dupes = bind.execute(sa.text(query)).all()
        if dupes:
            sample = ", ".join(f"{row.w!r} x{row.n}" for row in dupes)
            # Merge by hand (keep the row learners reference): a guess here could
            # delete someone's review history.
            raise RuntimeError(f"{name}: merge these duplicate vocabulary rows first: {sample}")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_vocab_lower_word_pos "
        "ON vocabulary_items (lower(word), part_of_speech)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_vocab_word_sense "
        "ON vocabulary_items (lower(word), md5(lower(btrim(definition)))) "
        f"WHERE {SENSE_INDEX_WHERE}"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_vocab_word_sense")
    op.execute("DROP INDEX IF EXISTS uq_vocab_lower_word_pos")
