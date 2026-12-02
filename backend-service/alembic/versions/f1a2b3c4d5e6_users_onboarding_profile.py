"""users.onboarding_profile: JSON for onboarding answers without a column

Revision ID: f1a2b3c4d5e6
Revises: e5a7c9b1d3f2
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e5a7c9b1d3f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    return "onboarding_profile" in {c["name"] for c in inspector.get_columns("users")}


def upgrade() -> None:
    if not _has_column():
        op.add_column("users", sa.Column("onboarding_profile", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    if _has_column():
        op.drop_column("users", "onboarding_profile")
