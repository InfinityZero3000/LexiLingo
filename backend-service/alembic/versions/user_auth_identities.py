"""user_auth_identities: a provider's stable subject id per account (Sign in with Apple)

Apple sends the email only at the first sign-in, so later sign-ins are matched by `sub`.
Expand-only: a new table; downgrade drops it.

Revision ID: user_auth_identities
Revises: f1c3e5a7b9d2
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "user_auth_identities"
down_revision: str | None = "f1c3e5a7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_auth_identities",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email_at_link", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("provider", "subject", name="uq_user_auth_identities_provider_subject"),
    )
    op.create_index("ix_user_auth_identities_user_id", "user_auth_identities", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_auth_identities_user_id", table_name="user_auth_identities")
    op.drop_table("user_auth_identities")
