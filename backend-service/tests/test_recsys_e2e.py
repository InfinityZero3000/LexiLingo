"""RecSys v2 through FastAPI, PostgreSQL and optionally a live RecGraph fixture."""

import os
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.course import Course, Lesson, Unit
from app.models.product_event import ProductEvent
from app.models.progress import UserCourseProgress
from app.models.vocabulary import UserVocabulary, VocabularyItem, VocabularyReview
from app.routes.learner_card import get_learner_card
from app.services import rec_policy
from app.services.recommendation_client import RecommendationClient

ROOT = "/api/v1/recommendations"
VOCAB = ROOT + "?surface=vocab&limit=10"


@pytest.fixture(autouse=True)
def rollout(monkeypatch):
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)


def word(title, level="B1", **kwargs):
    return VocabularyItem(
        word=title,
        definition="A trusted definition",
        difficulty_level=level,
        part_of_speech="NOUN",
        cefr_source="manual",
        content_status="trusted",
        **kwargs,
    )


async def feed(client, headers, path=VOCAB):
    response = await client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize("level", ["A1", "A2", "B1", "B2", "C1", "C2"])
def test_all_limits_and_levels(level):
    for n in range(1, 31):
        for adaptive in ("easier", "balanced", "harder"):
            profile = dict(level=level, adaptive=adaptive, allow_stretch=True)
            quotas = rec_policy.quotas(profile, n)
            assert sum(quotas.values()) == n
            assert min(quotas.values()) >= 0
            assert (
                sum(
                    q
                    for name, q in quotas.items()
                    if name not in rec_policy.allowed_levels(profile)
                )
                <= n // 10
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("live", [False, True])
async def test_b1_discovery_feedback_and_cache(
    async_client, db_session, test_user, auth_headers, monkeypatch, live
):
    if live:
        url = os.getenv("RECSYS_TEST_AI_URL")
        if not url:
            pytest.skip("Run with local tests.rec_graph_app and RECSYS_TEST_AI_URL")
        monkeypatch.setattr(settings, "AI_SERVICE_URL", url)
        monkeypatch.setenv("AI_ADMIN_API_KEY", "local-rec-fixture-key")
    test_user.level = "B1"
    test_user.goal = "ielts"
    for level in ["A1", "A2", "B1", "B2", "C1", "C2"]:
        db_session.add_all(
            word(f"{level}sample{i}", level, tags={"topic": "science"}) for i in range(25)
        )
    db_session.add_all(word(basic) for basic in ("I", "do", "we", "where"))
    await db_session.commit()
    data = await feed(async_client, auth_headers)
    assert data["learner_level"] == "B1"
    assert data["strategy"] == ("rec_graph" if live else "local"), data
    assert data["degraded"] is not live
    assert Counter(row["level"] for row in data["items"]) == dict(A2=2, B1=6, B2=2)
    assert all(row["item_type"] == "vocab" and row["topic"] == "science" for row in data["items"])
    assert not {"I", "do", "we", "where"}.intersection(row["title"] for row in data["items"])
    if live:
        assert (await feed(async_client, auth_headers))["cache_hit"]
    removed = set()
    for item, action in zip(data["items"][:2], ("skip", "known"), strict=True):
        removed.add(item["item_id"])
        event_id = uuid.uuid4()
        for _ in range(2):
            reply = await async_client.post(
                ROOT + "/feedback",
                headers=auth_headers,
                json={
                    "event_id": str(event_id),
                    "item_id": item["item_id"],
                    "action": action,
                    "recommendation_id": item["recommendation_id"],
                },
            )
            assert reply.status_code == 200, reply.text
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(ProductEvent)
                .where(ProductEvent.event_id == event_id)
            )
            == 1
        )
    refreshed = await feed(async_client, auth_headers)
    assert len(refreshed["items"]) == 10
    assert not removed.intersection(item["item_id"] for item in refreshed["items"])


@pytest.mark.asyncio
async def test_ten_unseen_after_eighty_saved(async_client, db_session, test_user, auth_headers):
    test_user.level = "B1"
    words = [word(f"word{i:03}") for i in range(90)]
    db_session.add_all(words)
    await db_session.flush()
    db_session.add_all(UserVocabulary(user_id=test_user.id, vocabulary_id=w.id) for w in words[:80])
    await db_session.commit()
    data = await feed(async_client, auth_headers)
    assert {row["title"] for row in data["items"]} == {w.word for w in words[80:]}


@pytest.mark.asyncio
async def test_stretch_needs_goal_and_performance(
    async_client, db_session, test_user, auth_headers
):
    test_user.level = "B1"
    words = [
        word(f"{level}{i}", level) for level in ("A2", "B1", "B2", "C1", "C2") for i in range(10)
    ]
    db_session.add_all(words)
    await db_session.flush()
    saved = UserVocabulary(user_id=test_user.id, vocabulary_id=words[20].id)
    db_session.add(saved)
    await db_session.flush()
    db_session.add_all(
        VocabularyReview(user_vocabulary_id=saved.id, quality=4 if i < 16 else 1) for i in range(20)
    )
    await db_session.commit()
    before = await feed(async_client, auth_headers)
    assert not any(row["level"].startswith("C") for row in before["items"])
    test_user.goal = "ielts"
    await db_session.commit()
    after = await feed(async_client, auth_headers)
    assert Counter(row["level"] for row in after["items"]) == dict(A2=1, B1=6, B2=2, C1=1)


@pytest.mark.asyncio
async def test_path_excludes_all_enrolled_and_checks_prerequisites(
    db_session, async_client, test_user, auth_headers, test_lesson, test_course
):
    test_user.level = test_course.level = "B1"
    test_user.goal = "ielts"
    test_lesson.prerequisites = [uuid.uuid4()]
    db_session.add(
        UserCourseProgress(user_id=test_user.id, course_id=test_course.id, progress_percentage=20)
    )
    for i in range(9):
        course = Course(
            title=f"Course {i}",
            language="en",
            level="B2",
            is_published=True,
            tags=["ielts"] if i == 8 else [],
        )
        db_session.add(course)
        await db_session.flush()
        unit = Unit(course_id=course.id, title="Intro", order_index=0)
        db_session.add(unit)
        await db_session.flush()
        db_session.add(
            Lesson(
                course_id=course.id,
                unit_id=unit.id,
                title="Intro",
                order_index=0,
                content=test_lesson.content,
            )
        )
        if i < 7:
            db_session.add(
                UserCourseProgress(
                    user_id=test_user.id,
                    course_id=course.id,
                    progress_percentage=100,
                    last_activity_at=datetime.now(UTC) - timedelta(days=i + 1),
                )
            )
    await db_session.commit()
    path = ROOT + "/learning-path"
    body = await feed(async_client, auth_headers, path)
    assert body["current_lesson"] is None
    assert body["next_course"]["title"] == "Course 8"
    assert (await feed(async_client, auth_headers, ROOT + "?surface=practice"))["items"] == []
    for uri in (
        f"/api/v1/courses/{test_course.id}",
        f"/api/v1/learning/courses/{test_course.id}/roadmap",
    ):
        assert (await feed(async_client, auth_headers, uri))["units"][0]["lessons"][0]["is_locked"]
    response = await async_client.post(
        f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers
    )
    assert response.status_code == 409
    card = await get_learner_card(str(test_user.id), _caller="test", db=db_session)
    assert [c["title"] for c in card["suggested_courses"]] == ["Course 8", "Course 7"]
    test_lesson.prerequisites = []
    course.is_published = False
    await db_session.commit()
    data = await feed(async_client, auth_headers, path)
    assert data["current_lesson"]["item_id"] == str(test_lesson.id)
    assert data["next_course"]["title"] == "Course 7"


@pytest.mark.asyncio
async def test_invalid_rank_never_supplies_its_own_content(
    async_client, db_session, auth_headers, test_user, monkeypatch
):
    test_user.level = "B1"
    db_session.add(word("adapt"))
    await db_session.commit()

    async def rank(*args, **kwargs):
        return {"recommendations": [{"item_type": "course", "item_id": "unknown", "score": 1}]}

    monkeypatch.setattr(RecommendationClient, "rank", rank)
    data = await feed(async_client, auth_headers)
    assert data["degraded"]
    assert [i["title"] for i in data["items"]] == ["adapt"]


@pytest.mark.asyncio
async def test_impression_and_enrollment_invalidate_recommendations(
    async_client, db_session, auth_headers, test_user, test_course, test_lesson, test_unit
):
    test_course.level = test_user.level = "B1"
    second = Lesson(
        unit_id=test_unit.id,
        course_id=test_course.id,
        order_index=1,
        content=test_lesson.content,
        title="Follow-up",
        prerequisites=[test_lesson.id],
    )
    db_session.add_all([second, word("adapt"), word("feature")])
    await db_session.commit()
    data = await feed(async_client, auth_headers)
    item = data["items"][0]
    event = dict(
        event_id=str(uuid.uuid4()),
        event_name="content_interaction",
        source="recommendations",
        client_timestamp=datetime.now(UTC).isoformat(),
        properties=dict(
            action="impression",
            item_type="vocab",
            item_id=item["item_id"],
            surface="vocab",
            position=1,
            recommendation_id=item["recommendation_id"],
            strategy_version=data["strategy_version"],
        ),
    )
    assert (
        await async_client.post(
            "/api/v1/analytics/events", headers=auth_headers, json={"events": [event]}
        )
    ).status_code == 202
    fresh = await feed(async_client, auth_headers)
    assert [i["item_id"] for i in fresh["items"]] == [data["items"][1]["item_id"]]

    course_feed = ROOT + "?surface=course"
    path = ROOT + "/learning-path"
    assert (await feed(async_client, auth_headers, course_feed))["items"][0]["item_id"] == str(
        test_course.id
    )
    assert (
        await async_client.post(f"/api/v1/courses/{test_course.id}/enroll", headers=auth_headers)
    ).status_code in (200, 201)
    assert (await feed(async_client, auth_headers, course_feed))["items"] == []
    assert (await feed(async_client, auth_headers, path))["current_lesson"]["item_id"] == str(
        test_lesson.id
    )
    start = await async_client.post(
        f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers
    )
    attempt = start.json()["data"]["attempt_id"]
    for ex in test_lesson.content["exercises"]:
        answer = await async_client.post(
            f"/api/v1/learning/attempts/{attempt}/answer",
            headers=auth_headers,
            json=dict(
                question_id=ex["id"],
                question_type=ex["type"],
                user_answer=ex["correct_answer"],
                time_spent_ms=5000,
            ),
        )
        assert answer.json()["data"]["is_correct"]
    done = await async_client.post(
        f"/api/v1/learning/attempts/{attempt}/complete", headers=auth_headers
    )
    assert done.status_code == 200, done.text
    assert (await feed(async_client, auth_headers, path))["current_lesson"]["item_id"] == str(
        second.id
    )
    assert (await feed(async_client, auth_headers, ROOT + "?surface=practice"))["items"][0][
        "item_id"
    ] == str(second.id)


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RECSYS_FLUTTER_LIVE") != "1", reason="Requires Flutter SDK and local AI fixture"
)
async def test_live_flutter_and_recgraph(
    db_engine, db_session, auth_headers, test_user, test_course, test_lesson, monkeypatch
):
    """Flutter client → JWT protected HTTP API → PostgreSQL → RecGraph HTTP."""
    import asyncio
    import socket
    from pathlib import Path

    import uvicorn
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.database import get_db
    from app.main import app
    from app.models.games import GameWord

    # Alphabetical spellings let the real Flutter client solve the round
    # deterministically without reading private session data or bypassing grading.
    db_session.add_all(
        GameWord(
            word=w, definition="Test word", category="test", cefr_level="B1", letter_count=len(w)
        )
        for w in ("almost", "billowy", "chintz", "effort", "ghost")
    )
    monkeypatch.setattr(settings, "AI_SERVICE_URL", os.environ["RECSYS_TEST_AI_URL"])
    monkeypatch.setenv("AI_ADMIN_API_KEY", "local-rec-fixture-key")
    test_user.level = test_course.level = "B1"
    db_session.add(
        UserCourseProgress(user_id=test_user.id, course_id=test_course.id, progress_percentage=20)
    )
    course = Course(title="IELTS follow up", level="B2", language="en", is_published=True)
    db_session.add(course)
    await db_session.flush()
    unit = Unit(course_id=course.id, order_index=0, title="Introduction")
    db_session.add(unit)
    await db_session.flush()
    db_session.add(
        Lesson(
            title="Welcome",
            content=test_lesson.content,
            course_id=course.id,
            unit_id=unit.id,
            order_index=0,
        )
    )
    db_session.add_all(
        word(f"{level}word{i}", level) for level in ("A2", "B1", "B2") for i in range(30)
    )
    await db_session.commit()
    factory = async_sessionmaker(db_engine, expire_on_commit=False)

    async def sessions():
        async with factory() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        pytest.fail("Backend server stopped before startup")
                    await asyncio.sleep(0.02)
            token = auth_headers["Authorization"].split()[1]
            process = await asyncio.create_subprocess_exec(
                "flutter",
                "test",
                "--no-pub",
                f"--dart-define=RECSYS_TEST_API_URL=http://127.0.0.1:{port}/api/v1",
                f"--dart-define=RECSYS_TEST_TOKEN={token}",
                "test/integration/recommendations_live_test.dart",
                cwd=Path(__file__).resolve().parents[2] / "flutter-app",
            )
            try:
                assert await asyncio.wait_for(process.wait(), timeout=180) == 0
            finally:
                if process.returncode is None:
                    process.terminate()
                    await process.wait()
        finally:
            server.should_exit = True
            await task


@pytest.mark.asyncio
async def test_concurrent_outage_uses_one_rank_call(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from app.services.rec_ranking import rank_snapshot

    rank = AsyncMock(return_value=None)
    monkeypatch.setattr(RecommendationClient, "rank", rank)
    uid = uuid.uuid4()
    profile = {"strategy_version": "2", "level": "B1"}
    pool = [
        {
            "item_id": str(uuid.uuid4()),
            "item_type": "vocab",
            "title": "progress",
            "level": "B1",
            "payload": {},
        }
    ]
    responses = await asyncio.gather(
        *(rank_snapshot(uid, "vocab", 1, profile, pool) for _ in range(20))
    )
    rank.assert_awaited_once()
    assert all(result.degraded and result.items[0].title == "progress" for result in responses)


@pytest.mark.asyncio
async def test_cached_words_revalidate_publication_saves_and_level(
    async_client, db_session, test_user, test_course, auth_headers, monkeypatch
):
    from app.services import rec_ranking

    cached = {}

    async def read(key):
        return cached.get(key)

    async def write(key, value, ttl):
        cached[key] = value

    async def rank(self, *, candidates, **kwargs):
        return {
            "recommendations": [
                {"item_id": item["item_id"], "item_type": "vocab", "score": 0.5}
                for item in candidates
            ]
        }

    monkeypatch.setattr(rec_ranking, "get_cached", read)
    monkeypatch.setattr(rec_ranking, "set_cached", write)
    monkeypatch.setattr(RecommendationClient, "rank", rank)
    test_user.level = "B1"
    test_course.is_published = True
    special = word("priority", course_id=test_course.id, usage_frequency=500)
    db_session.add(special)
    db_session.add_all(word(f"fallback{i}") for i in range(45))
    db_session.add_all(word(f"advanced{i}", "C2") for i in range(10))
    await db_session.commit()

    first = await feed(async_client, auth_headers)
    assert first["items"][0]["title"] == "priority"
    assert (await feed(async_client, auth_headers))["cache_hit"]
    saved_id = uuid.UUID(first["items"][1]["item_id"])
    db_session.add(UserVocabulary(user_id=test_user.id, vocabulary_id=saved_id))
    test_course.is_published = False
    await db_session.commit()
    refreshed = await feed(async_client, auth_headers)
    assert not {str(special.id), str(saved_id)}.intersection(
        x["item_id"] for x in refreshed["items"]
    )
    assert len(refreshed["items"]) == 10
    test_user.level = "C2"
    await db_session.commit()
    advanced = await feed(async_client, auth_headers)
    assert [x["level"] for x in advanced["items"]] == ["C2"] * 10


@pytest.mark.asyncio
async def test_word_suggestions_do_not_need_the_rollout(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 0)
    test_user.level = "B1"
    words = [word(f"sample{i}") for i in range(12)]
    for item in words:
        item.content_status = "draft"
    db_session.add_all([*words, word("where")])
    await db_session.commit()

    data = await feed(async_client, auth_headers)
    assert data["strategy"] != "legacy"
    assert len(data["items"]) == 10
    assert "where" not in {row["title"] for row in data["items"]}

    item = data["items"][0]
    reply = await async_client.post(
        ROOT + "/feedback",
        headers=auth_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "item_id": item["item_id"],
            "action": "known",
            "recommendation_id": item["recommendation_id"],
        },
    )
    assert reply.status_code == 200, reply.text

    # The other surfaces still wait for the rollout.
    home = await feed(async_client, auth_headers, ROOT + "?surface=home&limit=5")
    assert home["strategy"] == "legacy"
