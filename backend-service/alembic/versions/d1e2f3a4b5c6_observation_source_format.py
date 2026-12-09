"""Keep the source and question format of each learner observation

Revision ID: d1e2f3a4b5c6
Revises: c0a1b2c3d4e5
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d1e2f3a4b5c6"
down_revision: str | None = "c0a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "learner_observation_events"
COLUMNS = (("question_format", 32), ("source", 40))


# Payloads are cleared 90 days after applying, so keep what they still say.
BACKFILL = (
    f"UPDATE {TABLE} SET source = lower(left(payload->>'source', 40)) "
    "WHERE source IS NULL AND payload->>'source' IS NOT NULL",
    f"UPDATE {TABLE} SET source = 'chat' WHERE source IS NULL "
    "AND (payload->>'error_count' IS NOT NULL OR payload->>'skill' IS NOT NULL)",
    f"UPDATE {TABLE} SET question_format = 'self_grade' "
    "WHERE source = 'vocab_review' AND question_format IS NULL",
)


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    for name, width in COLUMNS:
        if name not in existing:
            op.add_column(TABLE, sa.Column(name, sa.String(length=width), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        for statement in BACKFILL:
            op.execute(statement)


def downgrade() -> None:
    existing = _columns()
    for name, _ in COLUMNS:
        if name in existing:
            op.drop_column(TABLE, name)
