"""Reminder preference API routes."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.reminder import UserReminderPreference
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.reminders import ReminderPreferenceResponse, ReminderPreferenceUpdate

router = APIRouter(prefix="/users/me/reminder-preferences", tags=["Reminder Preferences"])


def compute_next_check_at(
    time_text: str,
    timezone_name: str,
    now_utc: datetime | None = None,
) -> datetime:
    """Return the next UTC reminder check time for a local HH:MM preference."""
    from app.core.learner_time import next_local_time

    now_utc = now_utc or datetime.now(timezone.utc)
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        timezone_name = settings.REMINDER_DEFAULT_TIMEZONE
    return next_local_time(time_text, timezone_name, now_utc)


async def _get_or_create_preferences(
    db: AsyncSession,
    user: User,
) -> UserReminderPreference:
    result = await db.execute(
        select(UserReminderPreference).where(UserReminderPreference.user_id == user.id)
    )
    preference = result.scalar_one_or_none()
    if preference:
        return preference

    from app.core.learner_time import learner_clock

    # A new preference starts in the learner's own zone, the one their day follows.
    zone = learner_clock(user).current
    preference = UserReminderPreference(
        user_id=user.id,
        enabled=True,
        push_enabled=True,
        reminder_time_local="09:00",
        timezone=zone,
        next_check_at=compute_next_check_at("09:00", zone),
    )
    try:
        async with db.begin_nested():
            db.add(preference)
            await db.flush()
    except IntegrityError:
        existing = (
            await db.execute(
                select(UserReminderPreference).where(UserReminderPreference.user_id == user.id)
            )
        ).scalar_one_or_none()
        if existing is None:
            raise
        return existing
    await db.commit()
    await db.refresh(preference)
    return preference


@router.get("", response_model=ApiResponse[ReminderPreferenceResponse])
async def get_reminder_preferences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get or initialize current user's FSRS review reminder preferences."""
    preference = await _get_or_create_preferences(db, current_user)
    return ApiResponse(data=ReminderPreferenceResponse.model_validate(preference))


@router.put("", response_model=ApiResponse[ReminderPreferenceResponse])
async def update_reminder_preferences(
    update: ReminderPreferenceUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update current user's FSRS review reminder preferences."""
    preference = await _get_or_create_preferences(db, current_user)
    update_data = update.model_dump(exclude_unset=True)
    # users.timezone is the one zone: it moves the learner's day and mirrors into this row.
    zone = update_data.pop("timezone", None)
    if zone is not None:
        from app.core.learner_time import set_learner_timezone
        from app.services.xp_service import lock_reward_user

        user = await lock_reward_user(db, current_user)
        await set_learner_timezone(db, user, zone)
        await db.refresh(preference)

    for field, value in update_data.items():
        setattr(preference, field, value)

    preference.next_check_at = compute_next_check_at(
        preference.reminder_time_local,
        preference.timezone,
    )
    preference.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(preference)
    return ApiResponse(data=ReminderPreferenceResponse.model_validate(preference))
