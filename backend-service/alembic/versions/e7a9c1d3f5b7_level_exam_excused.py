"""level_exam_attempts.status may be 'excused' (an admin voided a failed sitting)

Expand-only: widens the CHECK constraint. Downgrade turns excused rows back into
expired ones, the closest status the old constraint allows.

Revision ID: e7a9c1d3f5b7
Revises: d6f8a0b2c4e5
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e7a9c1d3f5b7"
down_revision: str | None = "d6f8a0b2c4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "level_exam_attempts"
NAME = "ck_level_exam_attempts_status"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(NAME, type_="check")
        batch.create_check_constraint(NAME, "status IN ('in_progress', 'submitted', 'expired', 'excused')")


def downgrade() -> None:
    op.execute(f"UPDATE {TABLE} SET status = 'expired' WHERE status = 'excused'")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(NAME, type_="check")
        batch.create_check_constraint(NAME, "status IN ('in_progress', 'submitted', 'expired')")
