"""Indexes the retention rules search by

Revision ID: b7d1f3a5c9e2
Revises: f3a5c7e9b1d4
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.migration_ops import create_index_concurrently, drop_index_concurrently

revision: str = "b7d1f3a5c9e2"
down_revision: str | None = "f3a5c7e9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = (
    ("ix_learner_errors_created_at", "learner_errors", "created_at"),
    ("ix_notifications_created_at", "notifications", "created_at"),
    ("ix_lesson_attempts_started_at", "lesson_attempts", "started_at"),
)


def upgrade() -> None:
    for name, table, column in INDEXES:
        create_index_concurrently(name, table, [column])


def downgrade() -> None:
    for name, table, _column in reversed(INDEXES):
        drop_index_concurrently(name, table)
