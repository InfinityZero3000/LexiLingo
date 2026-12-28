"""The reminder zone is copied from a column the model no longer names."""

from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.models.reminder import UserReminderPreference
from scripts import backfill_learner_timezone as script


async def test_a_chosen_reminder_zone_becomes_the_learner_zone(db_session, db_engine, test_user, monkeypatch):
    monkeypatch.setattr(script, "AsyncSessionLocal", lambda: AsyncSessionLocal(bind=db_engine))
    await db_session.execute(
        text("ALTER TABLE user_reminder_preferences ADD COLUMN IF NOT EXISTS timezone varchar(64)")
    )
    db_session.add(UserReminderPreference(user_id=test_user.id))
    await db_session.flush()
    await db_session.execute(text("UPDATE user_reminder_preferences SET timezone = 'Asia/Dubai'"))
    await db_session.commit()

    assert await script.backfill(write=False) == {"Asia/Dubai": 1}
    await db_session.refresh(test_user)
    assert test_user.timezone is None
    await script.backfill(write=True)
    await db_session.refresh(test_user)
    assert test_user.timezone == "Asia/Dubai"
