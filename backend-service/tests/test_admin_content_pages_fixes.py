import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Unit
from app.models.vocabulary import VocabularyItem


async def _seed_words(db: AsyncSession) -> None:
    rows = [
        ("apple", "A1", "táo"),
        ("apricot", "A2", "mơ"),
        ("banana", "A1", "chuối"),
        ("100%_sure", "B1", "chắc chắn"),
        ("zebra", "B2", "ngựa vằn"),
    ]
    for word, level, vi in rows:
        db.add(
            VocabularyItem(
                word=word,
                definition=f"def {word}",
                translation={"vi": vi},
                part_of_speech="noun",
                difficulty_level=level,
            )
        )
    await db.commit()


@pytest.mark.asyncio
async def test_vocabulary_list_reports_total_and_paginates(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
) -> None:
    await _seed_words(db_session)
    first = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"limit": 2, "offset": 0})).json()
    second = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"limit": 2, "offset": 2})).json()
    assert first["total"] == 5
    assert len(first["data"]) == 2 and len(second["data"]) == 2
    assert {w["word"] for w in first["data"]}.isdisjoint({w["word"] for w in second["data"]})


@pytest.mark.asyncio
async def test_vocabulary_search_and_level_filter_run_on_the_server(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
) -> None:
    await _seed_words(db_session)
    body = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"search": "AP"})).json()
    assert body["total"] == 2
    assert [w["word"] for w in body["data"]] == ["apple", "apricot"]

    body = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"search": "chuối"})).json()
    assert [w["word"] for w in body["data"]] == ["banana"]

    body = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"level": "A1"})).json()
    assert body["total"] == 2

    body = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"search": "ap", "level": "A2"})).json()
    assert [w["word"] for w in body["data"]] == ["apricot"]


@pytest.mark.asyncio
async def test_vocabulary_search_treats_wildcards_literally(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
) -> None:
    await _seed_words(db_session)
    body = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"search": "%"})).json()
    assert [w["word"] for w in body["data"]] == ["100%_sure"]


@pytest.mark.asyncio
async def test_vocabulary_can_be_created_without_a_translation(
    async_client: AsyncClient, admin_headers: dict
) -> None:
    response = await async_client.post(
        "/api/v1/admin/vocabulary",
        headers=admin_headers,
        params={"word": "notranslation", "definition": "a word with no Vietnamese yet"},
    )
    assert response.status_code == 200, response.text
    listed = (await async_client.get("/api/v1/admin/vocabulary", headers=admin_headers, params={"search": "notranslation"})).json()
    assert listed["total"] == 1


@pytest.mark.asyncio
async def test_lesson_estimated_minutes_is_persisted_and_returned(
    async_client: AsyncClient, admin_headers: dict, test_unit: Unit
) -> None:
    created = await async_client.post(
        "/api/v1/admin/lessons",
        headers=admin_headers,
        json={
            "unit_id": str(test_unit.id),
            "title": "Long lesson",
            "order_index": 0,
            "lesson_type": "lesson",
            "estimated_minutes": 25,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["estimated_minutes"] == 25

    listed = await async_client.get("/api/v1/admin/lessons", headers=admin_headers, params={"unit_id": str(test_unit.id)})
    assert listed.status_code == 200, listed.text
    assert [l["estimated_minutes"] for l in listed.json()["data"]] == [25]
