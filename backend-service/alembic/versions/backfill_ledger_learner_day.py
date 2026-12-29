"""The learner day of XP rows written before the column

Touches only rows nothing writes to, in a transaction of its own: next to a foreign key on `users`
it would hold that table's lock for as long as it runs.

Revision ID: f3a5c7e9b1d4
Revises: d2f4b6a8c0e1
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f3a5c7e9b1d4"
down_revision: str | None = "d2f4b6a8c0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Before learner_time.CUTOVER every learner's day was the UTC date.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL TIME ZONE 'UTC'")  # the cast reads the session zone when the column has one
    op.execute("UPDATE xp_transactions SET learner_day = date(created_at) WHERE learner_day IS NULL")


def downgrade() -> None:
    pass
