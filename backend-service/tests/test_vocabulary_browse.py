"""The library's "All words" tab pages through the whole word list and shows its size."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.vocabulary import vocabulary_crud
from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem


async def _seed(db: AsyncSession) -> None:
    rows = [
        VocabularyItem(
            word=f"apple{i:02d}",
            definition=f"Fruit number {i}",
            part_of_speech=PartOfSpeech.NOUN,
            difficulty_level=DifficultyLevel.A1 if i < 5 else DifficultyLevel.B1,
        )
        for i in range(8)
    ]
    rows.append(
        VocabularyItem(
            word="applause",
            definition="n/a",
            part_of_speech=PartOfSpeech.NOUN,
            difficulty_level=DifficultyLevel.A1,
        )
    )
    db.add_all(rows)
    await db.commit()


@pytest.mark.asyncio
async def test_count_matches_what_the_list_can_show(db_session: AsyncSession):
    await _seed(db_session)
    assert await vocabulary_crud.count_vocabulary_items(db_session) == 8
    assert await vocabulary_crud.count_vocabulary_items(db_session, difficulty_level="A1") == 5
    assert await vocabulary_crud.count_vocabulary_items(db_session, search_term="APPLE0") == 8
    listed = await vocabulary_crud.get_vocabulary_items(db_session, limit=100)
    assert len(listed) == 8


@pytest.mark.asyncio
async def test_search_pages_with_offset_and_level(db_session: AsyncSession):
    await _seed(db_session)
    first = await vocabulary_crud.search_vocabulary(db_session, "apple", limit=3)
    second = await vocabulary_crud.search_vocabulary(db_session, "apple", limit=3, offset=3)
    assert [w.word for w in first] == ["apple00", "apple01", "apple02"]
    assert [w.word for w in second] == ["apple03", "apple04", "apple05"]
    b1 = await vocabulary_crud.search_vocabulary(db_session, "apple", limit=10, difficulty_level="B1")
    assert [w.word for w in b1] == ["apple05", "apple06", "apple07"]


@pytest.mark.asyncio
async def test_count_route_is_public_and_returns_total(async_client, db_session: AsyncSession):
    await _seed(db_session)
    response = await async_client.get("/api/v1/vocabulary/items/count?search=apple&difficulty_level=B1")
    assert response.status_code == 200
    assert response.json() == {"total": 3}


@pytest.mark.asyncio
async def test_search_route_forwards_offset(async_client, db_session: AsyncSession):
    await _seed(db_session)
    response = await async_client.get("/api/v1/vocabulary/items?search=apple&limit=2&offset=6")
    assert response.status_code == 200
    assert [w["word"] for w in response.json()] == ["apple06", "apple07"]
