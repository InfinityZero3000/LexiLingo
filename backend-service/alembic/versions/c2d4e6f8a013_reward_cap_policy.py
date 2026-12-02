"""Persist trusted daily-cap policy for reward accounting.

Revision ID: c2d4e6f8a013
Revises: d3e5f7a9b124
"""

from alembic import op
import sqlalchemy as sa

revision = "c2d4e6f8a013"
down_revision = "d3e5f7a9b124"
branch_labels = None
depends_on = None


def upgrade():
    # Legacy rows retain their previous cap treatment. Achievement-source
    # exclusions remain in the query; newly reconstructed lesson/challenge
    # entries are explicitly marked false by trusted server writers.
    op.add_column(
        "xp_transactions",
        sa.Column(
            "counts_toward_daily_cap",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade():
    op.drop_column("xp_transactions", "counts_toward_daily_cap")
