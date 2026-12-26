"""Level exam races, run against a real Postgres: SQLite ignores FOR UPDATE.

Two submits of one sitting both graded it (two tries for one cooldown), and two
starts could both see "ready" and open two sittings.
"""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.content import QuestionItem
from app.models.proficiency import LevelAssessmentTest, LevelExamAttempt
from app.services import level_exam_service as exam

BASE = "/api/v1/proficiency/level-exam"


def _auth(user_id) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(user_id)})}"}


@pytest.fixture
async def client(db_engine, test_user):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        user = await s.get(type(test_user), test_user.id)
        user.level = user.certified_level = "A1"
        for i in range(exam.MIN_SECTION_POOL):
            s.add(
                QuestionItem(
                    prompt=f"A2 question {i}",
                    question_type="mcq",
                    options=["right", "wrong one", "wrong two", "wrong three"],
                    answer={"correct": "right"},
                    difficulty_level="A2",
                    is_active=True,
                )
            )
        await s.commit()

    async def _db():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            yield c, maker
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_concurrent_starts_open_one_sitting(client, test_user):
    c, maker = client
    results = await asyncio.gather(
        *[c.post(f"{BASE}/start", headers=_auth(test_user.id)) for _ in range(3)]
    )
    assert all(r.status_code == 200 for r in results), [(r.status_code, r.text) for r in results]
    assert len({r.json()["attempt_id"] for r in results}) == 1
    async with maker() as s:
        assert await s.scalar(select(func.count()).select_from(LevelExamAttempt)) == 1


@pytest.mark.asyncio
async def test_concurrent_submits_grade_once(client, test_user):
    c, maker = client
    paper = (await c.post(f"{BASE}/start", headers=_auth(test_user.id))).json()
    answers = {q["id"]: "right" for s in paper["sections"] for q in s["questions"]}
    results = await asyncio.gather(
        *[
            c.post(
                f"{BASE}/{paper['attempt_id']}/submit",
                json={"answers": answers},
                headers=_auth(test_user.id),
            )
            for _ in range(3)
        ]
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409, 409], [(r.status_code, r.text) for r in results]
    async with maker() as s:
        assert await s.scalar(select(func.count()).select_from(LevelAssessmentTest)) == 1
