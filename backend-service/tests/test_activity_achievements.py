import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.achievement_catalog import ACTIVITY_ACHIEVEMENTS
from app.models.gamification import Achievement, UserAchievement
from app.models.games import XPTransaction
from app.models.progress import DailyActivity
from app.models.user import User
from app.services.achievement_checker_service import (
    AchievementCheckerService,
    unlock_after_activity,
)
from scripts import backfill_achievements
from scripts.backfill_achievements import ACHIEVEMENT_SEED, BADGE_FILES

ASSETS = Path(__file__).parents[2] / "flutter-app" / "assets" / "badges"


def test_every_seeded_achievement_has_its_own_row_and_art():
    slugs = [item["slug"] for item in ACHIEVEMENT_SEED]
    names = [item["name"] for item in ACHIEVEMENT_SEED]
    assert len(set(slugs)) == len(slugs) == 78
    assert len(set(names)) == len(names)
    assert not [s for s in slugs if not (ASSETS / BADGE_FILES[s]).is_file()]


async def _learner(db_session, **fields) -> User:
    name = uuid.uuid4().hex[:12]
    user = User(email=f"{name}@example.com", username=name, hashed_password="x", **fields)
    db_session.add(user)
    for item in ACTIVITY_ACHIEVEMENTS:
        db_session.add(Achievement(**item))
    await db_session.commit()
    return user


async def _slugs(db_session, user) -> set[str]:
    unlocked = await AchievementCheckerService(db_session).check_by_trigger(user.id, "activity")
    return {a.slug for a in unlocked}


@pytest.mark.asyncio
async def test_nothing_unlocks_without_activity(db_session):
    user = await _learner(db_session)
    assert await _slugs(db_session, user) == set()


@pytest.mark.asyncio
async def test_activity_unlocks_only_what_was_done(db_session):
    user = await _learner(db_session, certified_level="B1")
    db_session.add(XPTransaction(user_id=user.id, amount=5, base_amount=5, source="news", source_detail="news_quiz", source_id="a"))
    # Reading time is not a chapter quiz. Two chunks of one video are one video.
    db_session.add(XPTransaction(user_id=user.id, amount=5, base_amount=5, source="book", source_detail="reading_time", source_id="b"))
    for source, source_id in [
        *(("podcast", f"https://feed/{n}") for n in range(5)),
        *(("youtube", f"video{n}:0") for n in range(4)),
        ("youtube", "video0:1"),
    ]:
        db_session.add(XPTransaction(user_id=user.id, amount=5, base_amount=5, source=source, source_id=source_id, duration_seconds=300))
    # Inside a future summer window.
    db_session.add(DailyActivity(user_id=user.id, activity_date=date(2027, 7, 1), xp_earned=10))
    await db_session.commit()

    assert await _slugs(db_session, user) == {
        "news_starter", "podcast_explorer", "event_summer", "cefr_a1", "cefr_a2", "cefr_b1",
    }


@pytest.mark.asyncio
async def test_chunks_of_one_episode_are_one_episode(db_session):
    user = await _learner(db_session)
    for n in range(5):
        db_session.add(XPTransaction(
            user_id=user.id, amount=5, base_amount=5, source="podcast",
            source_id=f"ep:0123456789abcdef0123:{n}", duration_seconds=300,
        ))
    await db_session.commit()

    assert "podcast_explorer" not in await _slugs(db_session, user)


@pytest.mark.asyncio
async def test_unlocked_badges_are_not_measured_again(db_session, monkeypatch):
    user = await _learner(db_session)
    for row in await db_session.scalars(select(Achievement).where(Achievement.condition_type == "news_quiz")):
        db_session.add(UserAchievement(user_id=user.id, achievement_id=row.id))
    await db_session.commit()
    asked: set[str] = set()
    measure = AchievementCheckerService._get_user_stats

    async def spy(self, user_id, condition_types=None, pending=None):
        asked.update(condition_types)
        return await measure(self, user_id, condition_types, pending)

    monkeypatch.setattr(AchievementCheckerService, "_get_user_stats", spy)
    await _slugs(db_session, user)

    assert "ielts_attempt" in asked and "news_quiz" not in asked


@pytest.mark.asyncio
async def test_unlock_after_activity_commits_the_badge_and_its_reward(db_session):
    user = await _learner(db_session, certified_level="A1")
    await unlock_after_activity(db_session, user.id)
    await db_session.rollback()

    await db_session.refresh(user)
    assert user.total_xp == 20
    assert await _slugs(db_session, user) == set()


@pytest.mark.asyncio
async def test_missing_only_seed_keeps_admin_edits(db_session, monkeypatch):
    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr(backfill_achievements, "AsyncSessionLocal", session)
    db_session.add(Achievement(**{**ACHIEVEMENT_SEED[0], "badge_icon": "/media/badges/mine.png"}))
    await db_session.commit()

    await backfill_achievements.seed_achievements(missing_only=True)

    assert await db_session.scalar(select(func.count(Achievement.id))) == 78
    assert await db_session.scalar(
        select(Achievement.badge_icon).where(Achievement.slug == "first_steps")
    ) == "/media/badges/mine.png"
