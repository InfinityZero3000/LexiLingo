"""The one writer of the activity feed: a moment worth telling the people who follow a learner."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.public_profile import PUBLIC
from app.models.gamification import Achievement, ActivityFeed
from app.models.user import User

LEVEL_UP = "level_up"
ACHIEVEMENT = "achievement"
STREAK_MILESTONE = "streak_milestone"
LEAGUE_RESULT = "league_result"

STREAK_MILESTONES = frozenset({7, 14, 30, 60, 100, 180, 365})


def _publish(db: AsyncSession, user_id: UUID, activity_type: str, message: str, data: dict) -> None:
    """Joins the caller's transaction, so the feed never tells of something that was rolled back."""
    # What happens while an account is private stays private when it is opened again.
    is_public = select(User.profile_visibility == PUBLIC).where(User.id == user_id).scalar_subquery()
    db.add(ActivityFeed(
        user_id=user_id, activity_type=activity_type, message=message, activity_data=data, is_public=is_public,
    ))


def publish_level_up(db: AsyncSession, user_id: UUID, level: int) -> None:
    _publish(db, user_id, LEVEL_UP, f"Reached level {level}.", {"level": level})


def publish_achievement(db: AsyncSession, user_id: UUID, achievement: Achievement) -> None:
    _publish(
        db, user_id, ACHIEVEMENT, f"Unlocked {achievement.name}.",
        {"name": achievement.name, "slug": achievement.slug, "badge_icon": achievement.badge_icon},
    )


def publish_streak(db: AsyncSession, user_id: UUID, days: int) -> None:
    if days in STREAK_MILESTONES or (days and days % 365 == 0):
        _publish(db, user_id, STREAK_MILESTONE, f"Kept a {days}-day streak.", {"days": days})


def publish_league_result(
    db: AsyncSession, user_id: UUID, *, week_start: str, league: str, place: int, gems: int
) -> None:
    _publish(
        db, user_id, LEAGUE_RESULT,
        f"Finished #{place} in the {league.capitalize()} league (+{gems} gems).",
        {"week_start": week_start, "league": league, "place": place, "gems": gems},
    )
