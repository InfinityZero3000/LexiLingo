"""users.profile_visibility and grammar_items.is_published

Expand-only. Existing grammar rows stay unpublished: learners never read them before.

Revision ID: a6c8e0f2b4d7
Revises: e2a4c6d8f0b1
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a6c8e0f2b4d7"
down_revision: str | None = "e2a4c6d8f0b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("profile_visibility", sa.String(10), nullable=False, server_default="public")
    )
    op.create_check_constraint(
        "ck_users_profile_visibility", "users", "profile_visibility IN ('public', 'private')"
    )
    op.add_column(
        "grammar_items", sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("grammar_items", "is_published")
    op.drop_constraint("ck_users_profile_visibility", "users", type_="check")
    op.drop_column("users", "profile_visibility")
