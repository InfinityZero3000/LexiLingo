"""Double XP doubles every capped XP source, not only games and challenges.

The shop sells "Earn double XP for 1 hour". Lessons, vocabulary review and the
content surfaces (/xp/award) used to ignore it, so most of what a learner did
during the hour earned the normal amount.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gamification import ShopItem, UserInventory
from app.services.xp_service import apply_xp_boost, award_xp_transaction


async def _activate_boost(db: AsyncSession, user_id, multiplier: int = 2) -> None:
    item = ShopItem(
        name="Double XP",
        description="d",
        item_type="double_xp",
        price_gems=25,
        effects={"multiplier": multiplier, "duration_hours": 1},
    )
    db.add(item)
    await db.flush()
    now = datetime.now(timezone.utc)
    db.add(
        UserInventory(
            user_id=user_id,
            shop_item_id=item.id,
            quantity=0,
            is_active=True,
            activated_at=now,
            expires_at=now + timedelta(hours=1),
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_no_boost_leaves_xp_alone(db_session: AsyncSession, test_user):
    assert await apply_xp_boost(db_session, test_user.id, 15) == (15, 1.0)


@pytest.mark.asyncio
async def test_lesson_and_review_xp_is_scaled(db_session: AsyncSession, test_user):
    await _activate_boost(db_session, test_user.id, multiplier=3)
    assert await apply_xp_boost(db_session, test_user.id, 15) == (45, 3)
    assert await apply_xp_boost(db_session, test_user.id, 0) == (0, 1.0)


@pytest.mark.asyncio
async def test_content_xp_picks_up_the_boost_by_itself(
    db_session: AsyncSession, test_user
):
    await _activate_boost(db_session, test_user.id)
    result = await award_xp_transaction(
        db=db_session,
        user=test_user,
        source="podcast",
        base_xp=10,
        source_id="episode-1:0",
    )
    assert result.xp_awarded == 20


@pytest.mark.asyncio
async def test_an_explicit_multiplier_is_not_boosted_again(
    db_session: AsyncSession, test_user
):
    """Games pass the boost themselves; it must not be applied twice."""
    await _activate_boost(db_session, test_user.id)
    result = await award_xp_transaction(
        db=db_session,
        user=test_user,
        source="game",
        base_xp=10,
        source_id="game-1",
        item_multiplier=2.0,
    )
    assert result.xp_awarded == 20
