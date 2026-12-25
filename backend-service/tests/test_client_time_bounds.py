"""Client-claimed time is clamped and rewards nothing; study time comes from server timestamps."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.client_time import (
    MAX_ANSWER_MS,
    MAX_ATTEMPT_MS,
    MAX_ATTEMPT_SECONDS,
    MAX_RESUMABLE_SECONDS,
    clamp_duration,
    is_fast_answer,
    server_attempt_ms,
)
from app.models.games import XPTransaction
from app.models.progress import DailyActivity, QuestionAttempt
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    UserVocabulary,
    VocabularyItem,
    VocabularyReview,
)
from app.routes.ielts import SaveAnswersRequest, SubmitAttemptRequest
from app.schemas.proficiency import ExerciseResult, GradedBatch
from app.schemas.progress import AnswerSubmitRequest
from app.schemas.vocabulary import ReviewSubmission

MC = "00000000-0000-0000-0000-000000000001"
HUGE_MS = 10**9


def _answer(time_spent_ms: int = HUGE_MS) -> dict:
    return {
        "question_id": MC,
        "question_type": "multiple_choice",
        "user_answer": "Grammar fundamentals",
        "time_spent_ms": time_spent_ms,
    }


def test_request_durations_clamp_rather_than_refuse() -> None:
    assert AnswerSubmitRequest(**_answer()).time_spent_ms == MAX_ANSWER_MS
    assert AnswerSubmitRequest(**_answer(-5)).time_spent_ms == 0
    assert AnswerSubmitRequest(**_answer(1234)).time_spent_ms == 1234
    assert ReviewSubmission(quality=4, time_spent_ms=HUGE_MS).time_spent_ms == MAX_ANSWER_MS
    assert ReviewSubmission(quality=4, time_spent_ms=3.7e12).time_spent_ms == MAX_ANSWER_MS
    with pytest.raises(ValidationError):
        AnswerSubmitRequest(**_answer("forever"))  # type: ignore[arg-type]


def test_exercise_result_duration_is_clamped_for_every_builder() -> None:
    common = dict(exercise_type="lesson", skill="reading", difficulty_level="A1", is_correct=True, score=100)
    assert ExerciseResult(**common, time_spent_seconds=10**7).time_spent_seconds == MAX_ATTEMPT_SECONDS
    batch = GradedBatch(**common, answered_count=3, correct_count=3, time_spent_seconds=10**7)
    assert batch.time_spent_seconds == MAX_ATTEMPT_SECONDS


def test_numeric_strings_clamp_and_fractions_round() -> None:
    assert clamp_duration("1500", MAX_ANSWER_MS) == 1500
    assert clamp_duration(" 9e9 ", MAX_ANSWER_MS) == MAX_ANSWER_MS
    assert clamp_duration(1500.6, MAX_ANSWER_MS) == 1501
    assert clamp_duration("1500.4", MAX_ANSWER_MS) == 1500
    assert clamp_duration("-3", MAX_ANSWER_MS) == 0
    assert clamp_duration("nan", MAX_ANSWER_MS) == "nan"
    assert AnswerSubmitRequest(**_answer("2500.5")).time_spent_ms == 2500  # banker's rounding, like round()
    with pytest.raises(ValidationError):
        ReviewSubmission(quality=4, time_spent_ms="inf")


def test_ielts_resumable_time_clamps_to_seven_days() -> None:
    assert SaveAnswersRequest(answers={}, time_spent_seconds=2**40).time_spent_seconds == MAX_RESUMABLE_SECONDS
    assert SubmitAttemptRequest(time_spent_seconds=-1).time_spent_seconds == 0
    assert SubmitAttemptRequest(time_spent_seconds=3 * 86400).time_spent_seconds == 3 * 86400


def test_fast_answer_needs_the_claim_and_the_server_to_agree() -> None:
    assert is_fast_answer(2_000, 20_000)
    assert not is_fast_answer(12_000, 1_000)  # the client says slow
    assert not is_fast_answer(2_000, 45_000)  # the server saw slow


def test_attempt_time_is_capped_by_wall_clock_and_two_hours() -> None:
    now = datetime.now(UTC)
    assert server_attempt_ms(10 * 3_600_000, now - timedelta(hours=5), now) == MAX_ATTEMPT_MS
    assert 29_000 <= server_attempt_ms(HUGE_MS, now - timedelta(seconds=30), now) <= 31_000
    assert server_attempt_ms(4_000, now - timedelta(hours=1), now) == 4_000


@pytest.mark.asyncio
async def test_huge_claim_is_stored_clamped_and_attempt_time_is_server_measured(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer", headers=auth_headers, json=_answer()
    )
    assert response.status_code == 200, response.text
    saved = await db_session.scalar(
        select(QuestionAttempt).where(QuestionAttempt.lesson_attempt_id == test_lesson_attempt.id)
    )
    assert saved.time_spent_ms == MAX_ANSWER_MS  # the claim, kept as a diagnostic
    await db_session.refresh(test_lesson_attempt)
    assert test_lesson_attempt.time_spent_ms < 60_000  # what the server saw


@pytest.mark.asyncio
async def test_one_answer_gap_counts_at_most_ten_minutes(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    test_lesson_attempt.started_at = datetime.now(UTC) - timedelta(hours=1)
    await db_session.commit()
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer", headers=auth_headers, json=_answer(500)
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["xp_earned"] == 10  # an hour is not a fast answer, whatever was claimed
    await db_session.refresh(test_lesson_attempt)
    assert test_lesson_attempt.time_spent_ms == MAX_ANSWER_MS


@pytest.mark.asyncio
@pytest.mark.parametrize(("claim_ms", "started_ago_s", "xp"), [(2_000, 20, 12), (15_000, 0, 10), (2_000, 45, 10)])
async def test_fast_bonus_on_the_answer_route(
    async_client, db_session, auth_headers, test_lesson_attempt, claim_ms, started_ago_s, xp
):
    test_lesson_attempt.started_at = datetime.now(UTC) - timedelta(seconds=started_ago_s)
    await db_session.commit()
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer", headers=auth_headers, json=_answer(claim_ms)
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["xp_earned"] == xp


@pytest.mark.asyncio
async def test_completion_with_a_huge_claim_credits_server_time_only(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt
):
    test_lesson_attempt.total_questions = 1
    await db_session.commit()
    answered = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer", headers=auth_headers, json=_answer()
    )
    assert answered.status_code == 200, answered.text
    done = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete", headers=auth_headers
    )
    assert done.status_code == 200, done.text
    body = done.json()["data"]
    assert body["passed"] is True
    assert body["time_spent_seconds"] < 60
    ledger = await db_session.scalar(
        select(XPTransaction).where(XPTransaction.user_id == test_user.id, XPTransaction.source == "lesson")
    )
    assert ledger is not None and ledger.duration_seconds < 60
    activity = await db_session.scalar(select(DailyActivity).where(DailyActivity.user_id == test_user.id))
    assert activity.study_time_minutes == 0


@pytest.mark.asyncio
async def test_a_resumed_legacy_attempt_is_capped_at_two_hours(
    async_client, db_session, auth_headers, test_lesson_attempt
):
    # An attempt opened before this change carries the client's running sum.
    test_lesson_attempt.started_at = datetime.now(UTC) - timedelta(hours=5)
    test_lesson_attempt.time_spent_ms = 10 * 3_600_000
    test_lesson_attempt.score = 90
    await db_session.commit()
    done = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete", headers=auth_headers
    )
    assert done.status_code == 200, done.text
    assert done.json()["data"]["time_spent_seconds"] == MAX_ATTEMPT_SECONDS


async def _word(db, user, name: str, due: bool = True) -> UserVocabulary:
    word = VocabularyItem(
        word=name, definition=f"A definition for {name}",
        part_of_speech=PartOfSpeech.NOUN, difficulty_level=DifficultyLevel.A1,
    )
    db.add(word)
    await db.flush()
    owned = UserVocabulary(
        user_id=user.id, vocabulary_id=word.id,
        next_review_date=datetime.now(UTC) - timedelta(days=1) if due else None,
    )
    db.add(owned)
    user.has_seeded_basic_words = True
    await db.commit()
    return owned


@pytest.mark.asyncio
async def test_review_time_cannot_exceed_what_the_server_saw_pass(
    async_client, db_session, auth_headers, test_user
):
    owned = await _word(db_session, test_user, "timebound")
    other = await _word(db_session, test_user, "previous", due=False)
    # The learner's previous review, of another card, was 30 seconds ago.
    other.last_reviewed_at = datetime.now(UTC) - timedelta(seconds=30)
    await db_session.commit()
    response = await async_client.post(
        f"/api/v1/vocabulary/review/{owned.id}", headers=auth_headers,
        json={"quality": 4, "time_spent_ms": HUGE_MS},
    )
    assert response.status_code == 200, response.text
    ledger = await db_session.scalar(
        select(XPTransaction).where(XPTransaction.user_id == test_user.id, XPTransaction.source == "vocab_review")
    )
    assert ledger is not None and ledger.duration_seconds <= 31
    stored = await db_session.scalar(
        select(VocabularyReview).where(VocabularyReview.user_vocabulary_id == owned.id)
    )
    assert stored.time_spent_ms == MAX_ANSWER_MS
    activity = await db_session.scalar(select(DailyActivity).where(DailyActivity.user_id == test_user.id))
    assert activity.study_time_minutes == 0


@pytest.mark.asyncio
async def test_a_first_ever_review_is_bounded_by_the_clamp_alone(
    async_client, db_session, auth_headers, test_user
):
    owned = await _word(db_session, test_user, "firstever")
    response = await async_client.post(
        f"/api/v1/vocabulary/review/{owned.id}", headers=auth_headers,
        json={"quality": 4, "time_spent_ms": HUGE_MS},
    )
    assert response.status_code == 200, response.text
    ledger = await db_session.scalar(
        select(XPTransaction).where(XPTransaction.user_id == test_user.id, XPTransaction.source == "vocab_review")
    )
    assert ledger.duration_seconds == MAX_ANSWER_MS // 1000
