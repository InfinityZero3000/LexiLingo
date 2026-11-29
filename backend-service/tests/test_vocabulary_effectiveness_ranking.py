import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.vocabulary import UserVocabulary, VocabularyItem


async def _learners(db: AsyncSession, n: int) -> list[User]:
    users = [
        User(email=f"l{i}@x.co", username=f"learner{i}", hashed_password="x", is_active=True, is_verified=True)
        for i in range(n)
    ]
    db.add_all(users)
    await db.commit()
    return users


def _word(word: str) -> VocabularyItem:
    return VocabularyItem(
        word=word, definition=word, translation={"vi": word}, part_of_speech="noun", difficulty_level="A1"
    )


@pytest.mark.asyncio
async def test_hardest_words_rank_by_fractional_mastery_and_report_real_review_counts(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
) -> None:
    hard, easy = _word("zzz-hard"), _word("aaa-easy")
    db_session.add_all([hard, easy])
    learners = await _learners(db_session, 5)
    await db_session.commit()
    for i, user in enumerate(learners):
        db_session.add(
            UserVocabulary(
                user_id=user.id, vocabulary_id=hard.id,
                status="mastered" if i == 0 else "learning", total_reviews=10,
            )
        )
        db_session.add(
            UserVocabulary(
                user_id=user.id, vocabulary_id=easy.id,
                status="mastered" if i < 4 else "learning", total_reviews=2,
            )
        )
    await db_session.commit()

    response = await async_client.get("/api/v1/admin/analytics/vocabulary-effectiveness", headers=admin_headers)
    assert response.status_code == 200, response.text
    words = response.json()["hardest_words"] if "hardest_words" in response.json() else response.json()["data"]["hardest_words"]
    assert [w["word"] for w in words] == ["zzz-hard", "aaa-easy"]
    assert words[0]["mastery_rate"] == pytest.approx(20.0)
    assert words[0]["avg_reviews"] == pytest.approx(10.0)
    assert words[1]["avg_reviews"] == pytest.approx(2.0)
