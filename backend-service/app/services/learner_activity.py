"""When a learner last did something, read from what they did and never from their last sign-in."""

from sqlalchemy import exists, or_

from app.models.games import XPTransaction
from app.models.progress import LessonAttempt
from app.models.user import User
from app.services.xp_service import NON_LEAGUE_SOURCES


def active_between(start, end=None):
    """The learner earned league XP or started a lesson, even a failed one, in [start, end).

    daily_activities is not used: achievement XP and the weekly settlement write it for
    people who never opened the app.
    """
    earned = [XPTransaction.created_at >= start]
    started = [LessonAttempt.started_at >= start]
    if end is not None:
        earned.append(XPTransaction.created_at < end)
        started.append(LessonAttempt.started_at < end)
    return or_(
        exists().where(
            XPTransaction.user_id == User.id, XPTransaction.source.not_in(NON_LEAGUE_SOURCES), *earned
        ),
        exists().where(LessonAttempt.user_id == User.id, *started),
    )
