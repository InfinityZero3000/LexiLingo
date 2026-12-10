"""Drop the speaking and writing scores nothing could verify

Revision ID: f7a8b9c0d1e2
Revises: d1e2f3a4b5c6
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: str | None = "d1e2f3a4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Speaking and writing are UNMEASURED_SKILLS: nothing on the server grades them,
# so every stored score came from a client claim or a chat turn. No screen reads
# these rows any more; they would only mislead whoever reads the table next.
# Daily attempts stay (they count as activity for quests and achievements); the
# graded columns go back to zero, which is what new unverified rows now carry.
UNMEASURED = "('speaking', 'writing')"
PURGE = (
    f"DELETE FROM user_skill_scores WHERE lower(CAST(skill AS TEXT)) IN {UNMEASURED}",
    "UPDATE skill_daily_stats SET correct = 0, score_sum = 0, difficulty_sum = 0 "
    f"WHERE lower(CAST(skill AS TEXT)) IN {UNMEASURED}",
)


def upgrade() -> None:
    for statement in PURGE:
        op.execute(statement)


def downgrade() -> None:
    # The scores were never evidence, so there is nothing to put back; a
    # restore from the nightly dump brings the old rows back if ever needed.
    pass
