"""Applying ranking-agent jobs against a real database."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.gamification import UserInventory
from app.models.user import User
from app.services.item_effects_service import ItemEffectsService
from app.services.ranking_agent.achievement_batch import AchievementBatchEngine
from app.services.ranking_agent.apply import _apply_xp_event
from app.services.ranking_agent.xp_event import XPEventEngine

CONFIG = {"target": "all", "duration_hours": 24, "multiplier": 3.0, "name": "Holiday"}


@pytest.mark.asyncio
async def test_an_event_boost_runs_once(db_session, test_user):
    artifact = await XPEventEngine().calculate(db_session, CONFIG)
    await _apply_xp_event(db_session, artifact, CONFIG)
    await db_session.commit()
    items = ItemEffectsService(db_session)
    boost = await db_session.scalar(select(UserInventory).where(UserInventory.user_id == test_user.id))
    assert await items.get_xp_multiplier(test_user.id) == 3.0

    boost.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()
    used, _, _ = await items.use_item(test_user.id, boost.id)
    assert used is False
    assert await items.get_xp_multiplier(test_user.id) == 1.0


@pytest.mark.asyncio
async def test_an_event_runs_its_full_time_from_apply(db_session, test_user):
    artifact = await XPEventEngine().calculate(db_session, CONFIG)
    artifact["expires_at"] = (datetime.now(UTC) - timedelta(hours=6)).isoformat()
    before = datetime.now(UTC)
    result = await _apply_xp_event(db_session, artifact, CONFIG)
    await db_session.commit()
    boost = await db_session.scalar(select(UserInventory).where(UserInventory.user_id == test_user.id))
    assert before + timedelta(hours=24) <= boost.expires_at <= datetime.now(UTC) + timedelta(hours=24)
    assert result["expires_at"] == boost.expires_at.isoformat()


@pytest.mark.asyncio
async def test_achievement_batch_filters_by_certified_level(db_session):
    b1, a1 = (
        User(email=f"{level}@example.com", username=level, hashed_password="x", certified_level=level.upper())
        for level in ("b1", "a1")
    )
    db_session.add_all([b1, a1])
    await db_session.commit()
    found = await AchievementBatchEngine()._resolve_eligible_users(db_session, {"cefr_levels": ["b1"]})
    assert found == [b1.id]
