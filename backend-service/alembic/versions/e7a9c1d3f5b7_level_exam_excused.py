"""level_exam_attempts.status may be 'excused' (an admin voided a failed sitting)

Expand-only: widens the CHECK constraint. On Postgres the new constraint is added
NOT VALID and validated afterwards, so the table is not held under an exclusive lock
while existing rows are checked.

Downgrade maps excused -> expired, the closest status the old constraint allows: those
sittings count toward the cooldown and the failure run again. The `level_exam_excuse`
audit_logs rows keep the distinction.

Revision ID: e7a9c1d3f5b7
Revises: e7a9b1c3d5f6
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e7a9c1d3f5b7"
down_revision: str | None = "e7a9b1c3d5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "level_exam_attempts"
NAME = "ck_level_exam_attempts_status"
WIDE = "status IN ('in_progress', 'submitted', 'expired', 'excused')"
NARROW = "status IN ('in_progress', 'submitted', 'expired')"


def _replace(condition: str) -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint(NAME, TABLE, type_="check")
        op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK ({condition}) NOT VALID")
        op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {NAME}")
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(NAME, type_="check")
        batch.create_check_constraint(NAME, condition)


def upgrade() -> None:
    _replace(WIDE)


def downgrade() -> None:
    op.execute(f"UPDATE {TABLE} SET status = 'expired' WHERE status = 'excused'")
    _replace(NARROW)
