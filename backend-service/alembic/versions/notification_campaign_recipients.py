"""Who a campaign reaches and what happened, so an interrupted send never reaches anyone twice

Expand-only: one new table.

Revision ID: c4e8a1b3d5f7
Revises: d6a8c0e2f4b7
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import GUID, TZDateTime

revision: str = "c4e8a1b3d5f7"
down_revision: str | None = "d6a8c0e2f4b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notification_campaign_recipients",
        sa.Column("job_id", GUID(), nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("claimed_at", TZDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["notification_campaign_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("job_id", "user_id"),
    )
    op.create_index(
        "ix_notification_campaign_recipients_job_status",
        "notification_campaign_recipients",
        ["job_id", "status"],
    )
    op.create_index(
        "ix_notification_campaign_recipients_user_id", "notification_campaign_recipients", ["user_id"]
    )


def downgrade() -> None:
    op.drop_table("notification_campaign_recipients")
