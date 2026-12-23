"""Saving a lesson keeps what the editor did not send and refuses a stale copy."""
import asyncio
import copy

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import get_db
from app.crud.course import CourseCRUD
from app.main import app
from app.models.course import Lesson
from tests.test_course_publish_gate import approve, make_course, mc

SOURCE = {"title": "Open passage", "licence": "CC BY 4.0"}


def _url(lesson) -> str:
    return f"/api/v1/admin/lessons/{lesson.id}"


async def _detail(client, headers, lesson) -> dict:
    return (await client.get(_url(lesson), headers=headers)).json()["data"]


@pytest.fixture
async def saved(db_session):
    _, lesson = await make_course(db_session, content={"exercises": [mc("e1")], "source": SOURCE, "version": 2})
    return lesson


async def test_the_exercise_editor_cannot_drop_the_licence(async_client, admin_headers, saved):
    response = await async_client.put(
        f"{_url(saved)}/content", headers=admin_headers, json={"content": {"exercises": [mc("e1"), mc("e2")]}}
    )
    assert response.status_code == 200, response.text
    content = response.json()["data"]["content"]
    assert (content["source"], content["version"], len(content["exercises"])) == (SOURCE, 2, 2)


async def test_the_general_lesson_save_still_replaces_content(async_client, admin_headers, saved):
    response = await async_client.put(_url(saved), headers=admin_headers, json={"content": {"exercises": [mc("e1")]}})
    assert response.status_code == 200, response.text
    assert "source" not in (await _detail(async_client, admin_headers, saved))["content"]


async def test_a_stale_editor_is_refused_and_changes_nothing(async_client, admin_headers, saved):
    opened = (await _detail(async_client, admin_headers, saved))["content_hash"]

    async def save(question):
        exercise = {**mc("e1"), "question": question}
        return await async_client.put(
            f"{_url(saved)}/content", headers=admin_headers,
            json={"content": {"exercises": [exercise]}, "expected_content_hash": opened},
        )

    first = await save("Which one can you eat?")
    second = await save("Which one is furniture?")

    assert first.status_code == 200, first.text
    assert second.status_code == 409
    assert second.json()["error"]["details"] == {"reason": "lesson_changed"}
    stored = await _detail(async_client, admin_headers, saved)
    assert stored["content"]["exercises"][0]["question"] == "Which one can you eat?"
    assert stored["content_hash"] == first.json()["data"]["content_hash"] != opened


async def test_a_save_that_waited_for_another_sees_what_it_wrote(db_engine, admin_headers, async_client, saved):
    opened = (await _detail(async_client, admin_headers, saved))["content_hash"]
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def per_request():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = per_request
    async with (
        factory() as other,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=admin_headers) as client,
    ):
        await CourseCRUD.get_course_for_update(other, saved.course_id)
        waiting = asyncio.create_task(client.put(f"{_url(saved)}/content", json={
            "content": {"exercises": [{**mc("e1"), "question": "Late edit?"}]}, "expected_content_hash": opened,
        }))
        await asyncio.sleep(1)
        assert not waiting.done()  # it has read the old lesson and now waits for the course
        lesson = await other.get(Lesson, saved.id)
        lesson.content = {**lesson.content, "exercises": [{**mc("e1"), "question": "First edit?"}]}
        await other.commit()
        assert (await waiting).status_code == 409


async def test_a_review_is_not_a_conflict_and_an_unchanged_save_keeps_it(async_client, admin_headers, saved):
    opened = await _detail(async_client, admin_headers, saved)
    assert (await approve(async_client, admin_headers, saved)).status_code == 200

    response = await async_client.put(
        f"{_url(saved)}/content", headers=admin_headers,
        json={
            "content": {"exercises": copy.deepcopy(opened["content"]["exercises"])},
            "expected_content_hash": opened["content_hash"],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["review_status"] == "approved"
