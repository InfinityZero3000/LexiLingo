from uuid import uuid4

from app.core.config import settings
from app.models.reminder import ReminderDelivery, UserReminderPreference
from app.services.reminder_service import ReminderService


def test_reminder_models_have_expected_tables():
    assert UserReminderPreference.__tablename__ == "user_reminder_preferences"
    assert ReminderDelivery.__tablename__ == "reminder_deliveries"


def test_reminder_settings_exist_and_are_valid_types():
    assert isinstance(settings.REMINDERS_ENABLED, bool)
    assert isinstance(settings.REMINDER_DRY_RUN, bool)
    assert settings.REMINDER_DEFAULT_TIMEZONE == "Asia/Ho_Chi_Minh"
    assert settings.REMINDER_SCAN_BATCH_SIZE >= 1
    assert settings.REMINDER_SCAN_INTERVAL_SECONDS > 0


def test_celery_has_reminder_schedule():
    from app.core.celery_app import celery_app

    assert "scan-fsrs-reminders" in celery_app.conf.beat_schedule


def test_build_dedupe_key_is_channel_and_date_scoped():
    user_id = uuid4()
    service = ReminderService()

    key = service.build_dedupe_key(
        user_id=user_id,
        channel="push",
        local_date="2026-06-01",
    )

    assert key == f"vocabulary_review:{user_id}:2026-06-01:push"


# --- timezone validation -----------------------------------------------------

import pytest
from pydantic import ValidationError

from app.schemas.reminders import ReminderPreferenceUpdate


@pytest.mark.parametrize("alias", ["Asia/Saigon", "Asia/Calcutta", "Europe/Kiev"])
def test_legacy_timezone_aliases_browsers_still_report_are_accepted(alias):
    # Chrome on macOS reports Asia/Saigon; python:slim ships no alias table,
    # so without the tzdata package the whole preferences update was a 422.
    assert ReminderPreferenceUpdate(timezone=alias).timezone == alias


def test_tzdata_ships_with_the_app_not_just_the_os():
    # CI runners and dev machines have a system zoneinfo, the slim prod image
    # does not, so the alias test above cannot fail there. Guard the dependency.
    import importlib.util

    assert importlib.util.find_spec("tzdata") is not None


def test_timezone_must_be_an_iana_name():
    assert ReminderPreferenceUpdate(timezone="Europe/Paris").timezone == "Europe/Paris"
    with pytest.raises(ValidationError):
        ReminderPreferenceUpdate(timezone="Mars/Olympus")
