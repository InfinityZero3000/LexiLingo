"""question_bank: review state and provenance for AI-drafted exam questions

Revision ID: c5f7a9b1d3e8
Revises: admin_request_receipts
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c5f7a9b1d3e8"
down_revision: str | None = "admin_request_receipts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("question_bank", sa.Column("review_state", sa.String(length=20), nullable=True))
    op.add_column("question_bank", sa.Column("provenance", postgresql.JSONB(), nullable=True))
    op.create_index("ix_question_bank_review_state", "question_bank", ["review_state"])


def downgrade() -> None:
    op.drop_index("ix_question_bank_review_state", table_name="question_bank")
    op.drop_column("question_bank", "provenance")
    op.drop_column("question_bank", "review_state")
