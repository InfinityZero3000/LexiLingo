"""seed knowledge_graph permissions

Admin and super_admin get read/create/update on the prerequisite review. Idempotent.

Revision ID: f4a6b8c0d213
Revises: e3f5a7b9c102
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

from app.services.permission_seed import seed_permissions

revision: str = "f4a6b8c0d213"
down_revision: str | None = "e3f5a7b9c102"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy: a later catalog change must not rewrite what this migration did.
CATALOG = {"knowledge_graph": ["read", "create", "update"]}


def upgrade() -> None:
    seed_permissions(op.get_bind(), CATALOG)


def downgrade() -> None:
    # Permissions may have been edited by operators since; leave them in place.
    pass
