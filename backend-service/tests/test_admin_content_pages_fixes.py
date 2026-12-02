from datetime import datetime, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course, Unit
from app.models.gamification import Achievement, ShopItem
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


@pytest.mark.asyncio
async def test_admin_shop_achievements_and_vocabulary_return_created_at_and_filter_by_date(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            VocabularyItem(
                word="oldword",
                definition="old",
                translation={"vi": "cũ"},
                part_of_speech="noun",
                difficulty_level="A1",
                created_at=datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc),
            ),
            VocabularyItem(
                word="newverb",
                definition="new",
                translation={"vi": "mới"},
                part_of_speech="verb",
                difficulty_level="A1",
                created_at=datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc),
            ),
            ShopItem(
                name="Sample Item",
                description="Item desc",
                item_type="streak_freeze",
                price_gems=10,
                is_available=True,
            ),
            Achievement(
                name="Sample Badge",
                description="Badge desc",
                condition_type="lesson_complete",
                condition_value=1,
                category="lessons",
            ),
            Course(
                title="March Course",
                language="en",
                level="A1",
                is_published=False,
                created_at=datetime(2026, 3, 5, 12, 0, tzinfo=timezone.utc),
            ),
            Course(
                title="July Course",
                language="en",
                level="A1",
                is_published=False,
                created_at=datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc),
            ),
        ]
    )
    await db_session.commit()

    vocab_res = (
        await async_client.get(
            "/api/v1/admin/vocabulary",
            headers=admin_headers,
            params={"part_of_speech": "verb", "date_from": "2026-06-01", "date_to": "2026-06-30"},
        )
    ).json()
    assert vocab_res["total"] == 1
    assert vocab_res["data"][0]["word"] == "newverb"
    assert vocab_res["data"][0]["created_at"] is not None

    shop_res = (await async_client.get("/api/v1/admin/shop", headers=admin_headers)).json()
    assert shop_res["data"][0]["created_at"] is not None

    ach_res = (await async_client.get("/api/v1/admin/achievements", headers=admin_headers)).json()
    assert ach_res["data"][0]["created_at"] is not None

    courses_res = (
        await async_client.get(
            "/api/v1/admin/courses",
            headers=admin_headers,
            params={"date_from": "2026-07-01", "date_to": "2026-07-31"},
        )
    ).json()
    assert [c["title"] for c in courses_res["data"]["courses"]] == ["July Course"]

