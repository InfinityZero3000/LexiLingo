"""Add the Special shop bundles and the Hint Pack (2) no earlier migration inserted.

Revision ID: add_shop_bundle_items
Revises: e84ac92f01b5
"""

from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSON as PG_JSON


revision: str = "add_shop_bundle_items"
down_revision: Union[str, None] = "e84ac92f01b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (name, description, item_type, price_gems, effects)
ITEMS = (
    ("Hint Pack (2)", "Add 2 hints to your active lesson", "hint_pack", 5, {"quantity": 2}),
    ("Starter Bundle", "1 x Hint Pack (5), 1 x Heart Refill, 1 x Streak Freeze",
     "bundle", 40, {"pack": "starter"}),
    ("Streak Guard Bundle",
     "1 x Streak Freeze Pack (3), 1 x Double XP (1 hour), 1 x Heart Refill",
     "bundle", 80, {"pack": "streak"}),
    ("Gamer Bundle",
     "3 x Time Freeze, 2 x Skip Token, 3 x Magnifying Glass, 1 x Shield",
     "bundle", 70, {"pack": "gamer"}),
    ("XP Rush Bundle",
     "2 x Double XP (1 hour), 1 x Triple XP (1 hour), 2 x Score Multiplier",
     "bundle", 110, {"pack": "xp_rush"}),
)


def upgrade() -> None:
    connection = op.get_bind()
    insert = sa.text(
        "INSERT INTO shop_items (id, name, description, item_type, price_gems, "
        "effects, is_available, created_at) VALUES "
        "(:id, :name, :description, :item_type, :price_gems, :effects, true, NOW())"
    ).bindparams(
        sa.bindparam("id", type_=PG_UUID()),
        sa.bindparam("effects", type_=PG_JSON()),
    )
    for name, description, item_type, price_gems, effects in ITEMS:
        exists = connection.execute(
            sa.text("SELECT 1 FROM shop_items WHERE name = :name"), {"name": name}
        ).first()
        if not exists:
            connection.execute(
                insert,
                {
                    "id": uuid.uuid4(),
                    "name": name,
                    "description": description,
                    "item_type": item_type,
                    "price_gems": price_gems,
                    "effects": effects,
                },
            )


def downgrade() -> None:
    # Deleting a sold item would cascade into learners' inventories.
    op.execute("UPDATE shop_items SET is_available = false WHERE item_type = 'bundle'")
