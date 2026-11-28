"""Admin writes accept only colours the apps can draw; stored rows still load."""

import pytest
from pydantic import ValidationError

from app.schemas.course import UnitResponse, UnitUpdate
from app.schemas.course_category import CourseCategoryCreate, CourseCategoryResponse, CourseCategoryUpdate


@pytest.mark.parametrize("value", ["#16A34A", "#ff4d00", "#FF16A34A", "", None])
def test_drawable_colours_are_accepted(value):
    CourseCategoryCreate(name="Grammar", slug="grammar", color=value)
    CourseCategoryUpdate(color=value)
    UnitUpdate(background_color=value)


@pytest.mark.parametrize("value", ["red", "#FFF", "#12345", "16A34A", "#GGGGGG", "rgb(0,0,0)"])
def test_colours_the_apps_cannot_parse_are_refused(value):
    with pytest.raises(ValidationError):
        CourseCategoryCreate(name="Grammar", slug="grammar", color=value)
    with pytest.raises(ValidationError):
        CourseCategoryUpdate(color=value)
    with pytest.raises(ValidationError):
        UnitUpdate(background_color=value)


def test_a_stored_bad_colour_still_loads():
    from datetime import datetime, timezone
    import uuid

    now = datetime.now(timezone.utc)
    CourseCategoryResponse(
        id=uuid.uuid4(), name="Old", slug="old", color="red", course_count=0, created_at=now, updated_at=now
    )
    UnitResponse(
        id=uuid.uuid4(), course_id=uuid.uuid4(), title="Unit", order_index=0, background_color="red",
        created_at=now, updated_at=now,
    )


async def test_an_achievement_with_a_bad_badge_colour_is_refused(async_client, admin_headers):
    r = await async_client.post(
        "/api/v1/admin/achievements",
        params={"name": "Bad colour", "condition_type": "lessons_completed", "condition_value": 1, "badge_color": "red"},
        headers=admin_headers,
    )
    assert r.status_code == 422
