"""add grammar_items.summary_vi

Revision ID: d9f1b3c5e7a0
Revises: c8e0a2b4d6f9
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9f1b3c5e7a0"
down_revision: str | None = "c8e0a2b4d6f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("grammar_items", sa.Column("summary_vi", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("grammar_items", "summary_vi")
