"""The learner's day follows their time zone: users.timezone, previous_timezone,
timezone_effective_at and xp_transactions.learner_day.

Expand-only: four nullable columns, no default, no backfill. NULL timezone reads as
the default learner zone; NULL timezone_effective_at means "UTC until CUTOVER"
(app/core/learner_time.py), so the previous image keeps working on this schema.

Revision ID: c1e3a5b7d9f2
Revises: user_auth_identities
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c1e3a5b7d9f2"
down_revision: str | None = "user_auth_identities"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("previous_timezone", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("timezone_effective_at", sa.DateTime(), nullable=True))
    op.add_column("xp_transactions", sa.Column("learner_day", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("xp_transactions", "learner_day")
    op.drop_column("users", "timezone_effective_at")
    op.drop_column("users", "previous_timezone")
    op.drop_column("users", "timezone")
