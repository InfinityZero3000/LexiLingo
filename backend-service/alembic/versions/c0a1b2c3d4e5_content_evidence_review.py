"""Per-lesson review state, course publish records, AI draft evidence

Revision ID: c0a1b2c3d4e5
Revises: f1a2b3c4d5e6
Create Date: 2026-12-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.db_types import GUID, PortableJSON, TZDateTime

revision: str = "c0a1b2c3d4e5"
down_revision: str | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _job_fk_name() -> str | None:
    for fk in sa.inspect(op.get_bind()).get_foreign_keys("content_provenance"):
        if fk["constrained_columns"] == ["job_id"]:
            return fk.get("name")
    return None


def upgrade() -> None:
    existing = _columns("lessons")
    if "review_status" not in existing:
        op.add_column(
            "lessons",
            sa.Column(
                "review_status",
                sa.String(length=20),
                nullable=False,
                server_default="needs_review",
            ),
        )
        # Lessons already in front of learners stay live, marked as predating review.
        op.execute(
            "UPDATE lessons SET review_status = 'legacy' "
            "WHERE course_id IN (SELECT id FROM courses WHERE is_published) "
            "OR unit_id IN (SELECT u.id FROM units u JOIN courses c ON c.id = u.course_id "
            "WHERE c.is_published)"
        )
    if "reviewed_by" not in existing:
        op.add_column("lessons", sa.Column("reviewed_by", GUID(), nullable=True))
        if op.get_bind().dialect.name != "sqlite":
            op.create_foreign_key(
                "fk_lessons_reviewed_by_users", "lessons", "users", ["reviewed_by"], ["id"], ondelete="SET NULL"
            )
    if "reviewed_at" not in existing:
        op.add_column("lessons", sa.Column("reviewed_at", TZDateTime(), nullable=True))
    if "reviewed_content_hash" not in existing:
        op.add_column("lessons", sa.Column("reviewed_content_hash", sa.String(length=64), nullable=True))

    tables = _tables()
    if "course_publish_records" not in tables:
        op.create_table(
            "course_publish_records",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("course_id", GUID(), sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False),
            sa.Column("published_by", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("published_at", TZDateTime(), nullable=False),
            sa.Column("gate_report", PortableJSON(), nullable=False),
            sa.Column("overrides", PortableJSON(), nullable=False),
            sa.Column("lesson_hashes", PortableJSON(), nullable=False),
        )
        op.create_index("ix_course_publish_records_course_id", "course_publish_records", ["course_id"])
    if "lesson_generation_drafts" not in tables:
        op.create_table(
            "lesson_generation_drafts",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("lesson_id", GUID(), sa.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", GUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", TZDateTime(), nullable=False),
            sa.Column("expires_at", TZDateTime(), nullable=False),
            sa.Column("exercises_hash", sa.String(length=64), nullable=False),
            sa.Column("exercise_hashes", PortableJSON(), nullable=False),
            sa.Column("provenance", PortableJSON(), nullable=False),
        )
        op.create_index("ix_lesson_generation_drafts_lesson_id", "lesson_generation_drafts", ["lesson_id"])
        op.create_index("ix_lesson_generation_drafts_expires_at", "lesson_generation_drafts", ["expires_at"])

    if "content_provenance" in tables:
        _set_job_fk_ondelete("RESTRICT")


def _set_job_fk_ondelete(ondelete: str) -> None:
    if op.get_bind().dialect.name == "sqlite":
        return
    name = _job_fk_name()
    if name:
        op.drop_constraint(name, "content_provenance", type_="foreignkey")
    op.create_foreign_key(
        name or "content_provenance_job_id_fkey",
        "content_provenance",
        "content_agent_jobs",
        ["job_id"],
        ["id"],
        ondelete=ondelete,
    )


def downgrade() -> None:
    if "content_provenance" in _tables():
        _set_job_fk_ondelete("CASCADE")
    tables = _tables()
    if "lesson_generation_drafts" in tables:
        op.drop_table("lesson_generation_drafts")
    if "course_publish_records" in tables:
        op.drop_table("course_publish_records")
    existing = _columns("lessons")
    for column in ("reviewed_content_hash", "reviewed_at", "reviewed_by", "review_status"):
        if column in existing:
            op.drop_column("lessons", column)
