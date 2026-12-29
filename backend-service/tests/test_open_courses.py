"""Exercise the admin import path against an isolated, real SQLite database."""

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.database import Base, get_db
from app.models.course import Course, Lesson, Unit, exercise_shape_problems
from app.routes import admin_course_import
from app.schemas.course import Exercise
from app.services import open_courses


@pytest.fixture
async def catalog_client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [model.__table__ for model in (Course, Unit, Lesson)]
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all, tables=tables)
    api = FastAPI()
    api.include_router(admin_course_import.router)

    async def session():
        async with AsyncSession(engine) as db:
            yield db

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[admin_course_import.require_courses] = lambda: object()
    monkeypatch.setattr(admin_course_import, "invalidate_course_caches", AsyncMock())
    try:
        async with AsyncClient(
            transport=ASGITransport(app=api), base_url="http://test"
        ) as client:
            yield client, engine
    finally:
        await engine.dispose()


def test_bundled_exercises_follow_learner_contract():
    ids = set()
    for item in open_courses.catalog():
        draft = open_courses.build_draft(item)
        assert draft.units
        for unit in draft.units:
            assert unit.lessons
            for lesson in unit.lessons:
                assert 1 <= lesson.total_exercises <= 10
                for raw in lesson.content["exercises"]:
                    exercise = Exercise.model_validate(raw)
                    assert not exercise_shape_problems(raw)
                    assert exercise.id not in ids
                    ids.add(exercise.id)
                    if exercise.type == "multiple_choice":
                        choices = [option.text for option in exercise.options]
                        assert len(set(choices)) == len(choices) == 4
                        assert choices.count(exercise.correct_answer) == 1
                    else:
                        assert exercise.type == "fill_blank"
                        assert exercise.question.count("{blank}") == 1


async def test_preview_persist_and_reject_duplicates(catalog_client):
    client, engine = catalog_client
    path = "/admin/courses/open"
    assert (await client.post(f"{path}/missing/import")).status_code == 404
    before = (await client.get(f"{path}/catalog")).json()["data"]
    assert {item["key"] for item in before} == {"verbs", "grammar", "prepositions"}
    assert all(item["imported_id"] is None for item in before)
    item = next(row for row in before if row["key"] == "grammar")
    response = await client.post(f"{path}/grammar/import")
    assert response.status_code == 200, response.text
    cid = response.json()["data"]["id"]
    assert (await client.post(f"{path}/grammar/import")).status_code == 409
    after = (await client.get(f"{path}/catalog")).json()["data"]
    assert [row["imported_id"] for row in after if row["imported_id"]] == [cid]

    async with AsyncSession(engine) as db:
        course = (await db.scalars(select(Course))).one()
        assert str(course.id) == cid
        assert not course.is_published
        assert item["source"] in course.description
        units = (await db.scalars(select(Unit).order_by(Unit.order_index))).all()
        assert len(units) == len(item["units"])
        lessons = (
            await db.scalars(
                select(Lesson).join(Unit).order_by(Unit.order_index, Lesson.order_index)
            )
        ).all()
        assert (
            len(lessons)
            == course.total_lessons
            == sum(unit.total_lessons for unit in units)
        )
        assert course.total_xp == sum(lesson.xp_reward for lesson in lessons)
        preview = [lesson for unit in item["units"] for lesson in unit["lessons"]]
        for lesson, expected in zip(lessons, preview, strict=True):
            assert lesson.course_id == course.id
            assert lesson.review_status == "needs_review"
            assert lesson.content["provenance"]["origin"] == "import"
            assert lesson.total_exercises == len(expected["exercises"])
            for stored, raw in zip(
                lesson.content["exercises"], expected["exercises"], strict=True
            ):
                assert stored["question"] == raw["question"]
                assert stored["correct_answer"] == raw["correct_answer"]
