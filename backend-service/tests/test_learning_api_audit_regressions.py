"""Answer validation and serialization through real routes and PostgreSQL sessions."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.main import app
from app.models.progress import LessonAttempt, QuestionAttempt

pytestmark = pytest.mark.asyncio
QUESTION = "00000000-0000-0000-0000-000000000001"
ANSWER_PATH = "/api/v1/learning/attempts/{}/answer"


async def _counted_once(session, attempt) -> bool:
    """The attempt holds exactly one server-timed answer gap: start to the first answer."""
    first = await session.scalar(
        select(func.min(QuestionAttempt.created_at)).where(QuestionAttempt.lesson_attempt_id == attempt.id)
    )
    gap_ms = int((first - attempt.started_at).total_seconds() * 1000)
    return abs(attempt.time_spent_ms - gap_ms) <= 1


def _answer(question_id=QUESTION, answer="Grammar fundamentals"):
    return {
        "question_id": question_id,
        "question_type": "multiple_choice",
        "user_answer": answer,
        "time_spent_ms": 5000,
    }


@pytest.mark.parametrize("question_id", ["not-a-question", "1", ""])
async def test_unknown_question_does_not_change_attempt(
    async_client, db_session, auth_headers, test_lesson_attempt, question_id
):
    attempt = test_lesson_attempt
    before = (attempt.correct_answers, attempt.score, attempt.xp_earned, attempt.lives_remaining)
    response = await async_client.post(
        ANSWER_PATH.format(attempt.id),
        headers=auth_headers,
        json=_answer(question_id, ""),
    )
    assert response.status_code == 404, response.text
    await db_session.refresh(attempt)
    assert (attempt.correct_answers, attempt.score, attempt.xp_earned, attempt.lives_remaining) == before
    assert await db_session.scalar(
        select(func.count()).select_from(QuestionAttempt)
        .where(QuestionAttempt.lesson_attempt_id == attempt.id)
    ) == 0


async def test_blank_answer_to_real_question_is_wrong(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    response = await async_client.post(
        ANSWER_PATH.format(test_lesson_attempt.id), headers=auth_headers, json=_answer(answer="")
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["is_correct"] is False
    assert data["xp_earned"] == 0
    assert data["lives_remaining"] == 2
    await db_session.refresh(test_lesson_attempt)
    assert test_lesson_attempt.correct_answers == 0
    assert test_lesson_attempt.score == 0


@pytest.mark.parametrize("second_action", ["answer", "complete"])
async def test_overlapping_answer_serializes_before_retry_or_completion(
    db_engine, db_session, auth_headers, test_lesson_attempt, monkeypatch, second_action
):
    """Pause grading after the first request has acquired its locks.

    A second request uses a different connection. It must wait until grading
    commits, rather than double-recording the question or finishing stale state.
    Only the grading function is instrumented; all database operations are real.
    """
    from app.routes import learning

    attempt_id = test_lesson_attempt.id
    test_lesson_attempt.total_questions = 1
    await db_session.commit()
    await db_session.rollback()  # release any fixture read transaction
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)

    async def independent_db():
        async with sessions() as session:
            yield session

    first_grading = asyncio.Event()
    release_grading = asyncio.Event()
    original = learning._validate_answer
    calls = 0

    async def pause_first_grade(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_grading.set()
            await release_grading.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(learning, "_validate_answer", pause_first_grade)
    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = independent_db
    tasks = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = asyncio.create_task(client.post(
                ANSWER_PATH.format(attempt_id), headers=auth_headers, json=_answer()
            ))
            tasks.append(first)
            await asyncio.wait_for(first_grading.wait(), timeout=5)
            kwargs = {"json": _answer()} if second_action == "answer" else {}
            second = asyncio.create_task(client.post(
                f"/api/v1/learning/attempts/{attempt_id}/{second_action}",
                headers=auth_headers, **kwargs,
            ))
            tasks.append(second)
            # The second request must not finish while the first holds the row.
            done, _ = await asyncio.wait({second}, timeout=0.2)
            assert not done, "The overlapping request bypassed the in-progress answer"
            release_grading.set()
            responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)
            assert [response.status_code for response in responses] == [200, 200]
            first_data, second_data = [response.json()["data"] for response in responses]
            assert first_data["is_correct"] is True
            if second_action == "answer":
                assert second_data["question_attempt_id"] == first_data["question_attempt_id"]
                assert second_data["xp_earned"] == 0
            else:
                assert second_data["final_score"] == 100
    finally:
        release_grading.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override

    async with sessions() as verify:
        attempt = await verify.get(LessonAttempt, attempt_id)
        assert attempt.correct_answers == 1
        assert attempt.score == 100
        assert attempt.xp_earned == 12
        assert await _counted_once(verify, attempt)
        assert await verify.scalar(
            select(func.count()).select_from(QuestionAttempt)
            .where(QuestionAttempt.lesson_attempt_id == attempt_id)
        ) == 1
        assert (attempt.finished_at is not None) == (second_action == "complete")


async def test_client_cannot_select_a_weaker_grading_type(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    request = _answer("00000000-0000-0000-0000-000000000002", "not the answer")
    # Matching normalizes pair-less strings to an empty pair list; accepting
    # this client type used to make arbitrary answers match a fill-blank key.
    request["question_type"] = "matching"
    response = await async_client.post(
        ANSWER_PATH.format(test_lesson_attempt.id), headers=auth_headers, json=request
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["is_correct"] is False
    assert response.json()["data"]["xp_earned"] == 0
    saved = await db_session.scalar(select(QuestionAttempt).where(
        QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id
    ))
    assert saved.question_type == "fill_blank"
    assert saved.is_correct is False


async def test_client_cannot_turn_case_sensitive_choice_into_free_text(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    request = _answer(answer="grammar fundamentals")
    request["question_type"] = "fill_blank"
    response = await async_client.post(
        ANSWER_PATH.format(test_lesson_attempt.id), headers=auth_headers, json=request
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["is_correct"] is False
    saved = await db_session.scalar(select(QuestionAttempt).where(
        QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id
    ))
    assert saved.question_type == "multiple_choice"
    assert saved.is_correct is False


async def test_retry_of_last_heart_answer_replays_without_losing_more_lives(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    test_lesson_attempt.lives_remaining = 1
    await db_session.commit()
    path = ANSWER_PATH.format(test_lesson_attempt.id)
    request = _answer(answer="incorrect")
    first = await async_client.post(path, headers=auth_headers, json=request)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["lives_remaining"] == 0
    retry = await async_client.post(path, headers=auth_headers, json=request)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["question_attempt_id"] == first.json()["data"]["question_attempt_id"]
    assert retry.json()["data"]["lives_remaining"] == 0
    assert retry.json()["data"]["xp_earned"] == 0
    await db_session.refresh(test_lesson_attempt)
    assert await _counted_once(db_session, test_lesson_attempt)
    assert test_lesson_attempt.lives_remaining == 0
    assert await db_session.scalar(select(func.count()).select_from(QuestionAttempt).where(
        QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id
    )) == 1


async def test_real_learning_journey_updates_progress_badge_and_leaderboard(
    async_client, db_session, auth_headers, test_user, test_lesson, test_course
):
    """Exercise the public HTTP journey, without fabricating an already-passed attempt."""
    from app.models.gamification import Achievement

    badge = Achievement(
        name="Audit First Lesson", slug="audit_first_lesson", description="Pass one lesson",
        condition_type="lesson_complete", condition_value=1, gems_reward=5, xp_reward=0,
        is_hidden=False,
    )
    db_session.add(badge)
    await db_session.commit()
    enrolled = await async_client.post(
        f"/api/v1/courses/{test_course.id}/enroll", headers=auth_headers
    )
    assert enrolled.status_code in (200, 201), enrolled.text
    start = await async_client.post(
        f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers
    )
    assert start.status_code == 200, start.text
    attempt_id = start.json()["data"]["attempt_id"]
    assert start.json()["data"]["total_questions"] == 2
    for question_id, answer in [
        (QUESTION, "Grammar fundamentals"),
        ("00000000-0000-0000-0000-000000000002", "am"),
    ]:
        response = await async_client.post(
            ANSWER_PATH.format(attempt_id), headers=auth_headers, json=_answer(question_id, answer)
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["is_correct"] is True

    completed = await async_client.post(
        f"/api/v1/learning/attempts/{attempt_id}/complete", headers=auth_headers
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["data"]["passed"] is True
    assert completed.json()["data"]["final_score"] == 100
    assert str(badge.id) in completed.json()["data"]["achievements_unlocked"]
    replay = await async_client.post(
        f"/api/v1/learning/attempts/{attempt_id}/complete", headers=auth_headers
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["data"]["total_xp_earned"] == completed.json()["data"]["total_xp_earned"]
    assert replay.json()["data"]["achievements_unlocked"] == []

    progress = await async_client.get("/api/v1/progress/me", headers=auth_headers)
    assert progress.status_code == 200, progress.text
    summary = progress.json()["data"]["summary"]
    assert summary["lessons_completed"] == 1
    assert summary["total_xp"] > 0
    assert summary["current_streak"] == 1
    assert summary["achievements_unlocked"] == 1

    badges = await async_client.get("/api/v1/gamification/achievements/me", headers=auth_headers)
    assert badges.status_code == 200, badges.text
    assert str(badge.id) in {item["achievement"]["id"] for item in badges.json()["data"]}
    await db_session.refresh(test_user)
    board = await async_client.get(
        f"/api/v1/gamification/leaderboard?league={test_user.rank}", headers=auth_headers
    )
    assert board.status_code == 200, board.text
    entry = next(item for item in board.json()["data"]["entries"] if item["user_id"] == str(test_user.id))
    assert entry["xp_earned"] == summary["total_xp"]
    assert entry["lessons_completed"] == 1


async def test_missing_server_grading_type_rejects_without_attempt_mutation(
    async_client, db_session, auth_headers, test_lesson_attempt, test_lesson
):
    test_lesson.content = {
        "exercises": [{"id": "missing-type", "question": "Complete the sentence", "correct_answer": "am"}]
    }
    await db_session.commit()
    before = (
        test_lesson_attempt.correct_answers, test_lesson_attempt.score,
        test_lesson_attempt.xp_earned, test_lesson_attempt.lives_remaining,
        test_lesson_attempt.time_spent_ms,
    )
    response = await async_client.post(
        ANSWER_PATH.format(test_lesson_attempt.id), headers=auth_headers,
        json=_answer("missing-type", "am"),
    )
    assert response.status_code == 409, response.text
    await db_session.refresh(test_lesson_attempt)
    assert (
        test_lesson_attempt.correct_answers, test_lesson_attempt.score,
        test_lesson_attempt.xp_earned, test_lesson_attempt.lives_remaining,
        test_lesson_attempt.time_spent_ms,
    ) == before
    assert await db_session.scalar(select(func.count()).select_from(QuestionAttempt).where(
        QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id
    )) == 0


async def test_stored_ui_type_overrides_stale_base_type(
    async_client, db_session, auth_headers, test_lesson_attempt, test_lesson
):
    test_lesson.content = {
        "exercises": [{
            "id": "ui-wins", "type": "matching", "ui_type": "fill_in_the_blank",
            "question": "I {blank} learning", "correct_answer": "am",
        }]
    }
    await db_session.commit()
    request = _answer("ui-wins", "incorrect")
    request["question_type"] = "matching"
    response = await async_client.post(
        ANSWER_PATH.format(test_lesson_attempt.id), headers=auth_headers, json=request
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["is_correct"] is False
    saved = await db_session.scalar(select(QuestionAttempt).where(
        QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id
    ))
    assert saved.question_type == "fill_blank"


@pytest.mark.parametrize("persist_between_calls", [True, False])
async def test_zero_xp_lesson_activity_updates_weekly_entry_without_extra_xp(
    db_session, test_user, persist_between_calls
):
    """A learner joins the week with XP; unpaid replays then still count as lessons,
    including before the entry is flushed. A replay alone joins nothing."""
    from app.models.gamification import LeaderboardEntry
    from app.services.streak_service import record_daily_activity

    with db_session.no_autoflush:
        await record_daily_activity(
            db_session, test_user.id, xp_earned=0, lessons_completed=1, today=_utc_day()
        )
        assert not [row for row in db_session.new if isinstance(row, LeaderboardEntry)]
        await record_daily_activity(
            db_session, test_user.id, xp_earned=5, lessons_completed=1, today=_utc_day()
        )
        if persist_between_calls:
            await db_session.commit()
        else:
            staged = [row for row in db_session.new if isinstance(row, LeaderboardEntry)]
            assert len(staged) == 1
            assert staged[0].lessons_completed == 1
            assert staged[0].xp_earned == 5
        await record_daily_activity(
            db_session, test_user.id, xp_earned=0, lessons_completed=1, today=_utc_day()
        )
    await db_session.commit()
    rows = (await db_session.scalars(select(LeaderboardEntry).where(
        LeaderboardEntry.user_id == test_user.id
    ))).all()
    assert len(rows) == 1
    assert rows[0].lessons_completed == 2
    assert rows[0].xp_earned == 5
    assert rows[0].cohort == 1


async def test_first_zero_xp_replay_of_week_does_not_join_the_board(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt
):
    from datetime import UTC, datetime, timedelta

    from app.models.gamification import LeaderboardEntry
    from app.models.progress import LessonCompletion
    from app.services.level_service import total_xp_for_level
    from app.services.rank_service import apply_rank_info_to_user, calculate_rank

    test_user.numeric_level = 30
    test_user.total_xp = total_xp_for_level(30)
    test_user.level = "B2"
    test_user.certified_level = "B2"
    apply_rank_info_to_user(test_user, calculate_rank(30, "B2"))
    assert test_user.rank != "bronze"
    previous_total = test_user.total_xp
    previous_rank = test_user.rank
    test_lesson_attempt.score = 100
    test_lesson_attempt.correct_answers = test_lesson_attempt.total_questions
    test_lesson_attempt.xp_earned = 120
    db_session.add(LessonCompletion(
        user_id=test_user.id, lesson_id=test_lesson_attempt.lesson_id,
        is_passed=True, best_score=100, completed_at=datetime.now(UTC) - timedelta(days=8),
    ))
    await db_session.commit()

    completed = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete", headers=auth_headers
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["data"]["passed"] is True
    assert completed.json()["data"]["total_xp_earned"] == 0
    entry = await db_session.scalar(select(LeaderboardEntry).where(
        LeaderboardEntry.user_id == test_user.id
    ))
    await db_session.refresh(test_user)
    assert test_user.rank == previous_rank
    assert entry is None
    assert test_user.total_xp == previous_total


async def test_unpublishing_suspends_access_and_preserves_open_attempt(
    async_client, db_session, auth_headers, test_course, test_lesson_attempt
):
    attempt = test_lesson_attempt
    root = "/api/v1/learning"
    lesson = f"{root}/lessons/{attempt.lesson_id}"
    active = f"{root}/attempts/{attempt.id}"
    test_course.is_published = False
    await db_session.commit()
    for path in (
        f"{root}/courses/{test_course.id}/roadmap",
        f"{lesson}/content",
        f"{lesson}/context",
        f"{lesson}/exercises/{QUESTION}/audio",
    ):
        response = await async_client.get(path, headers=auth_headers)
        assert response.status_code == 404, path
        if "/lessons/" in path:
            assert response.json()["error"]["message"] == "Lesson not found"
    for path, body in (
        (f"{lesson}/start", {}),
        (f"{active}/answer", _answer()),
        (f"{active}/hint", {"question_id": QUESTION}),
        (f"{active}/complete", {}),
    ):
        response = await async_client.post(path, headers=auth_headers, json=body)
        assert response.status_code == 404, (path, response.text)
    await db_session.refresh(attempt)
    assert attempt.finished_at is None
    assert attempt.hints_used == attempt.correct_answers == attempt.xp_earned == 0
    test_course.is_published = True
    await db_session.commit()
    resumed = await async_client.post(f"{lesson}/start", headers=auth_headers)
    assert resumed.json()["data"]["attempt_id"] == str(attempt.id)


async def test_a_lesson_left_open_for_over_30_days_starts_again(async_client, db_session, auth_headers, test_lesson):
    path = f"/api/v1/learning/lessons/{test_lesson.id}/start"
    first = (await async_client.post(path, headers=auth_headers)).json()["data"]["attempt_id"]
    attempt = await db_session.get(LessonAttempt, uuid.UUID(first))
    attempt.started_at = datetime.now(timezone.utc) - timedelta(days=29)
    await db_session.commit()
    assert (await async_client.post(path, headers=auth_headers)).json()["data"]["attempt_id"] == first

    attempt.started_at = datetime.now(timezone.utc) - timedelta(days=31)
    await db_session.commit()
    assert (await async_client.post(path, headers=auth_headers)).json()["data"]["attempt_id"] != first
    await db_session.refresh(attempt)
    # Closed on the last day it could be resumed, so its minutes never count for today's quest.
    assert attempt.finished_at == attempt.started_at + timedelta(days=30) and attempt.passed is False


async def test_concurrent_starts_return_same_attempt(
    db_engine, auth_headers, test_lesson, monkeypatch
):
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    ready = asyncio.Barrier(2)

    async def independent_db():
        async with sessions() as session:
            await ready.wait()
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, independent_db)
    path = f"/api/v1/learning/lessons/{test_lesson.id}/start"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        responses = await asyncio.wait_for(asyncio.gather(
            client.post(path, headers=auth_headers),
            client.post(path, headers=auth_headers),
        ), timeout=10)
    assert [response.status_code for response in responses] == [200, 200]
    ids = {response.json()["data"]["attempt_id"] for response in responses}
    async with sessions() as session:
        active = await session.scalars(
            select(LessonAttempt.id).where(LessonAttempt.finished_at.is_(None))
        )
        assert [str(row) for row in active] == list(ids)


async def test_concurrent_duplicate_answers_award_xp_once_and_replay_same_score(
    db_engine, db_session, auth_headers, test_lesson_attempt, monkeypatch
):
    attempt_id = test_lesson_attempt.id
    test_lesson_attempt.total_questions = 2
    await db_session.commit()
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    ready = asyncio.Barrier(2)

    async def independent_db():
        async with sessions() as session:
            if ready is not None:
                await ready.wait()
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, independent_db)
    path = ANSWER_PATH.format(attempt_id)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        responses = await asyncio.wait_for(asyncio.gather(
            client.post(path, headers=auth_headers, json=_answer()),
            client.post(path, headers=auth_headers, json=_answer()),
        ), timeout=10)
        assert [response.status_code for response in responses] == [200, 200]
        results = [response.json()["data"] for response in responses]
        assert len({result["question_attempt_id"] for result in results}) == 1
        assert sorted(result["xp_earned"] for result in results) == [0, 12]
        assert [result["current_score"] for result in results] == [50, 50]
        assert all(result["is_correct"] for result in results)
        ready = None
        # A later retry with a changed answer must replay the saved result.
        replay = await client.post(path, headers=auth_headers, json=_answer(answer="wrong"))
        assert replay.status_code == 200, replay.text
        replayed = replay.json()["data"]
        assert replayed["question_attempt_id"] == results[0]["question_attempt_id"]
        assert replayed["is_correct"] is True
        assert replayed["xp_earned"] == 0
        assert replayed["current_score"] == 50

    async with sessions() as verify:
        attempt = await verify.get(LessonAttempt, attempt_id)
        assert (attempt.correct_answers, attempt.score, attempt.xp_earned) == (1, 50, 12)
        assert await _counted_once(verify, attempt)
        assert attempt.lives_remaining == 3
        assert await verify.scalar(
            select(func.count()).select_from(QuestionAttempt).where(
                QuestionAttempt.lesson_attempt_id == attempt_id,
                QuestionAttempt.question_id == QUESTION,
            )
        ) == 1


@pytest.mark.parametrize("question_id", [7, "x" * 255])
async def test_legacy_choice_uses_one_grading_rule_from_start_to_retry(
    async_client, db_session, auth_headers, test_lesson, question_id
):
    test_lesson.content = {"exercises": [{
        "id": question_id, "question": "Choose the country abbreviation",
        "options": [{"text": "US"}, "us", {"text": "them"}], "correct_answer": "US",
    }]}
    await db_session.commit()
    path = f"/api/v1/learning/lessons/{test_lesson.id}"
    start = await async_client.post(f"{path}/start", headers=auth_headers)
    assert start.status_code == 200, start.text
    attempt_id = start.json()["data"]["attempt_id"]
    content = await async_client.get(f"{path}/content", headers=auth_headers)
    assert content.status_code == 200, content.text
    question, = content.json()["data"]["exercises"]
    assert question["id"] == str(question_id)
    assert question["type"] == "multiple_choice"
    assert question["correct_answer"] == ""
    assert sorted(opt["text"] for opt in question["options"]) == ["US", "them", "us"]
    hint = await async_client.post(
        f"/api/v1/learning/attempts/{attempt_id}/hint", headers=auth_headers,
        json={"question_id": str(question_id)},
    )
    assert hint.status_code == 200, hint.text
    assert hint.json()["data"]["kind"] == question["hint_kind"] == "eliminate"

    # A client asking for case-insensitive grading cannot change the rule.
    request = {**_answer(question["id"], "us"), "question_type": "fill_blank"}
    for _ in range(2):
        answer = await async_client.post(
            ANSWER_PATH.format(attempt_id), headers=auth_headers, json=request
        )
        assert answer.status_code == 200, answer.text
        data = answer.json()["data"]
        assert data["is_correct"] is False
        assert data["lives_remaining"] == 2
        assert data["xp_earned"] == 0
    saved = (await db_session.scalars(select(QuestionAttempt))).one()
    assert saved.question_type == "multiple_choice"


@pytest.mark.parametrize("questions", [
    [{"type": "fill_blank"}],
    [{"id": "x" * 256, "type": "fill_blank"}],
    [{"id": 1, "type": "fill_blank"}, {"id": "1", "type": "fill_blank"}],
    [{"id": "a"}],
    [{"id": "a", "options": ["A"]}],
    [{"id": "a", "options": ["B", "C"]}],
    [{"id": "a", "options": ["A", {"text": " A "}]}],
    [{"id": "a", "options": ["A", {}]}],
    [{"id": "a", "type": "unsupported", "options": ["A", "B"]}],
])
async def test_ambiguous_exercise_blocks_content_and_start_without_creating_attempt(
    async_client, db_session, auth_headers, test_lesson, questions
):
    test_lesson.content = {"exercises": [
        {"question": "Choose", "correct_answer": "A", **q} for q in questions
    ]}
    await db_session.commit()
    path = f"/api/v1/learning/lessons/{test_lesson.id}"
    content = await async_client.get(f"{path}/content", headers=auth_headers)
    assert content.status_code == 409, content.text
    start = await async_client.post(f"{path}/start", headers=auth_headers)
    assert start.status_code == 409, start.text
    assert await db_session.scalar(select(func.count()).select_from(LessonAttempt)) == 0


def _utc_day():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).date()
