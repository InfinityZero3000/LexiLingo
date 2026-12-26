"""RevenueCat webhook: processed event ids, and the time of the event that last wrote an entitlement

Expand-only: one new table and one nullable column.

Revision ID: f1c3e5a7b9d2
Revises: e7a9c1d3f5b7
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.db_types import TZDateTime

revision: str = "f1c3e5a7b9d2"
down_revision: str | None = "e7a9c1d3f5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "revenuecat_webhook_events",
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("app_user_id", sa.String(length=200), nullable=True),
        sa.Column("environment", sa.String(length=16), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("event_at", TZDateTime(), nullable=True),
        sa.Column("received_at", TZDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_revenuecat_webhook_events_received_at",
        "revenuecat_webhook_events",
        ["received_at"],
    )
    op.add_column("user_entitlements", sa.Column("last_event_at", TZDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("user_entitlements", "last_event_at")
    op.drop_index("ix_revenuecat_webhook_events_received_at", table_name="revenuecat_webhook_events")
    op.drop_table("revenuecat_webhook_events")
