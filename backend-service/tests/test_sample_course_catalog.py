"""Quality checks for courses inserted by the development seed endpoint."""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sample_data_catalog import SAMPLE_COURSE_CATEGORIES, SAMPLE_COURSES
from app.models.course import Course, Lesson, Unit, exercise_shape_problems
from app.models.course_category import CourseCategory


def test_sample_course_catalog_is_consistent_and_playable():
    category_slugs = [category["slug"] for category in SAMPLE_COURSE_CATEGORIES]
    course_titles = [course["title"] for course in SAMPLE_COURSES]
    exercise_ids: list[str] = []

    assert len(category_slugs) == len(set(category_slugs))
    assert len(course_titles) == len(set(course_titles))

    for course in SAMPLE_COURSES:
        assert course["category_slug"] in category_slugs
        lessons = [lesson for unit in course["units"] for lesson in unit["lessons"]]
        assert lessons
        assert course["total_xp"] > 0
        assert course["estimated_duration"] > 0

        for lesson in lessons:
            exercises = lesson["exercises"]
            assert exercises
            for exercise in exercises:
                assert exercise_shape_problems(exercise) == [], exercise["id"]
                exercise_ids.append(exercise["id"])

    assert len(exercise_ids) == len(set(exercise_ids))


def test_travel_course_seed_has_complete_learning_path():
    travel_course = next(
        course for course in SAMPLE_COURSES if course["title"] == "English for Travel"
    )
    lessons = travel_course["units"][0]["lessons"]

    assert travel_course["level"] == "A2"
    assert travel_course["skill"] == "speaking"
    assert len(lessons) == 3
    assert all(lesson["outcome"] for lesson in lessons)
    assert travel_course["total_xp"] == sum(lesson["xp_reward"] for lesson in lessons)
    assert sum(len(lesson["exercises"]) for lesson in lessons) == 18


@pytest.mark.asyncio
async def test_admin_seed_is_idempotent_for_travel_course(
    async_client: AsyncClient,
    super_admin_headers: dict,
    db_session: AsyncSession,
    monkeypatch,
):
    from app.routes import admin_system

    monkeypatch.setattr(admin_system.settings, "APP_ENV", "development")

    for _ in range(2):
        response = await async_client.post("/api/v1/admin/seed", headers=super_admin_headers)
        assert response.status_code == 200

    categories = list(
        (
            await db_session.execute(
                select(CourseCategory).where(CourseCategory.slug == "conversation")
            )
        ).scalars()
    )
    course_count = await db_session.scalar(
        select(func.count(Course.id)).where(Course.title == "English for Travel")
    )
    unit_count = await db_session.scalar(
        select(func.count(Unit.id))
        .join(Course, Course.id == Unit.course_id)
        .where(Course.title == "English for Travel")
    )
    lesson_count = await db_session.scalar(
        select(func.count(Lesson.id))
        .join(Unit, Unit.id == Lesson.unit_id)
        .join(Course, Course.id == Unit.course_id)
        .where(Course.title == "English for Travel")
    )

    assert len(categories) == 1
    assert categories[0].course_count == 1
    assert (course_count, unit_count, lesson_count) == (1, 1, 3)


@pytest.mark.asyncio
async def test_reseeding_keeps_an_existing_course_and_the_progress_on_it(
    db_session: AsyncSession, test_user
):
    from app.models.progress import UserCourseProgress
    from app.services import admin_seed_service

    async def seed() -> tuple[int, int, int]:
        _, category_ids = await admin_seed_service.seed_course_categories(db_session)
        created = await admin_seed_service.seed_courses(db_session, category_ids)
        await db_session.commit()
        return created

    await seed()
    course_id = await db_session.scalar(
        select(Course.id).where(Course.title == "English for Travel")
    )
    db_session.add(UserCourseProgress(user_id=test_user.id, course_id=course_id))
    await db_session.commit()

    assert await seed() == (0, 0, 0)
    assert await db_session.scalar(
        select(UserCourseProgress.course_id).where(UserCourseProgress.user_id == test_user.id)
    ) == course_id


@pytest.mark.asyncio
async def test_seed_leaves_a_course_with_an_ambiguous_exercise_as_a_draft(
    db_session: AsyncSession, monkeypatch
):
    import copy

    from app.services import admin_seed_service

    catalog = copy.deepcopy(admin_seed_service.SAMPLE_COURSES)
    exercise = catalog[0]["units"][0]["lessons"][0]["exercises"][0]
    exercise.update(
        ui_type="multiple_choice",
        question="Pick one",
        options=["Cat", "cat.", "dog"],
        correct_answer="dog",
    )
    monkeypatch.setattr(admin_seed_service, "SAMPLE_COURSES", catalog)

    _, category_ids = await admin_seed_service.seed_course_categories(db_session)
    await admin_seed_service.seed_courses(db_session, category_ids)
    await db_session.commit()

    flags = dict(
        (await db_session.execute(select(Course.title, Course.is_published))).all()
    )
    assert flags[catalog[0]["title"]] is False


@pytest.mark.asyncio
async def test_seeded_courses_stay_drafts_until_their_lessons_are_reviewed(db_session: AsyncSession):
    from app.services import admin_seed_service

    _, category_ids = await admin_seed_service.seed_course_categories(db_session)
    await admin_seed_service.seed_courses(db_session, category_ids)
    await db_session.commit()

    assert not any(
        (await db_session.execute(select(Course.is_published))).scalars().all()
    )
    lessons = (await db_session.execute(select(Lesson))).scalars().all()
    assert {lesson.review_status for lesson in lessons} == {"needs_review"}
    assert {lesson.content["provenance"]["origin"] for lesson in lessons} == {"seed"}


@pytest.mark.asyncio
async def test_seed_publish_goes_through_a_publish_record_and_is_refused_in_production(
    db_session: AsyncSession, monkeypatch
):
    from app.core.config import settings
    from app.models.course import CoursePublishRecord
    from app.services import admin_seed_service

    _, category_ids = await admin_seed_service.seed_course_categories(db_session)
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    with pytest.raises(RuntimeError):
        await admin_seed_service.seed_courses(db_session, category_ids, publish=True)
    await db_session.rollback()
    monkeypatch.undo()

    _, category_ids = await admin_seed_service.seed_course_categories(db_session)
    await admin_seed_service.seed_courses(db_session, category_ids, publish=True)
    await db_session.commit()

    assert all((await db_session.execute(select(Course.is_published))).scalars().all())
    records = (await db_session.execute(select(CoursePublishRecord))).scalars().all()
    assert records and records[0].overrides == [{"check": "seed", "reason": "development seed"}]
