"""Every closed attempt leaves its graded answers as evidence once, and a hinted answer is weaker evidence."""

import inspect
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.games import XPTransaction
from app.models.gamification import ShopItem, UserInventory
from app.models.learner_state import LearnerConceptState
from app.models.proficiency import SkillDailyStat, UserSkillScore
from app.models.progress import DailyActivity, LessonAttempt, Streak
from app.routes import learning
from app.services import exercise_evidence
from app.services.learner_state import FORMAT_CONFIDENCE, record_concept_observation
from app.services.retention_service import RESUME_ATTEMPT_WITHIN

API = "/api/v1/learning"


@pytest.fixture
async def lesson(db_session: AsyncSession, test_lesson, test_course):
    test_course.level = "A1"
    test_lesson.skill = "grammar"
    test_lesson.content = {"exercises": [
        {
            "id": f"q{i}", "type": "multiple_choice", "ui_type": "grammar_correction",
            "question": f"Question {i}", "options": ["am", "is", "are", "be"],
            "correct_answer": "am", "concept_id": f"grammar:c{i}",
        }
        for i in range(5)
    ]}
    await db_session.commit()
    return test_lesson


async def _start(client, headers, lesson_id) -> dict:
    response = await client.post(f"{API}/lessons/{lesson_id}/start", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _answer(client, headers, attempt_id, index: int, answer: str) -> dict:
    response = await client.post(f"{API}/attempts/{attempt_id}/answer", headers=headers, json={
        "question_id": f"q{index}", "question_type": "multiple_choice",
        "user_answer": answer, "time_spent_ms": 3000,
    })
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _hint(client, headers, attempt_id, index: int) -> None:
    response = await client.post(
        f"{API}/attempts/{attempt_id}/hint", headers=headers, json={"question_id": f"q{index}"}
    )
    assert response.status_code == 200, response.text


async def _tally(db: AsyncSession) -> tuple[int, int]:
    row = (await db.execute(
        select(func.sum(SkillDailyStat.attempts), func.sum(SkillDailyStat.correct))
    )).one()
    return row[0] or 0, row[1] or 0


async def test_restarting_after_the_last_heart_keeps_the_answers_as_evidence_once(
    async_client, auth_headers, db_session, lesson
):
    first = await _start(async_client, auth_headers, lesson.id)
    await _answer(async_client, auth_headers, first["attempt_id"], 0, "am")
    for i in (1, 2, 3):
        last = await _answer(async_client, auth_headers, first["attempt_id"], i, "is")
    assert last["lives_remaining"] == 0
    assert await _tally(db_session) == (0, 0)  # a refill may still continue this attempt

    second = await _start(async_client, auth_headers, lesson.id)
    assert second["attempt_id"] != first["attempt_id"]
    assert second["lives_remaining"] == 3
    assert await _tally(db_session) == (4, 1)

    again = await _start(async_client, auth_headers, lesson.id)
    replay = await async_client.post(
        f"{API}/attempts/{first['attempt_id']}/complete", headers=auth_headers
    )
    assert again["attempt_id"] == second["attempt_id"]
    assert replay.json()["data"]["passed"] is False
    assert await _tally(db_session) == (4, 1)

    score = (await db_session.execute(select(UserSkillScore))).scalar_one()
    assert (score.exercises_completed, score.correct_exercises) == (4, 1)
    # Practice only: no XP, no active day, no streak for a failed run.
    assert await db_session.scalar(select(func.count()).select_from(XPTransaction)) == 0
    assert await db_session.scalar(select(func.count()).select_from(DailyActivity)) == 0
    assert (await db_session.scalar(select(func.max(Streak.current_streak)))) in (None, 0)


async def test_a_refilled_attempt_is_counted_once_when_it_is_completed(
    async_client, auth_headers, db_session, lesson, test_user
):
    attempt_id = (await _start(async_client, auth_headers, lesson.id))["attempt_id"]
    for i in (0, 1, 2):
        await _answer(async_client, auth_headers, attempt_id, i, "is")
    item = ShopItem(
        name="Heart Refill", description="x", item_type="heart_refill",
        price_gems=15, is_available=True, effects={"hearts": 3},
    )
    db_session.add(item)
    await db_session.flush()
    inventory = UserInventory(user_id=test_user.id, shop_item_id=item.id, quantity=1)
    db_session.add(inventory)
    await db_session.commit()
    used = await async_client.post(
        "/api/v1/gamification/inventory/use",
        json={"inventory_id": str(inventory.id)}, headers=auth_headers,
    )
    assert used.status_code == 200, used.text

    assert (await _start(async_client, auth_headers, lesson.id))["attempt_id"] == attempt_id
    for i in (3, 4):
        await _answer(async_client, auth_headers, attempt_id, i, "am")
    done = await async_client.post(f"{API}/attempts/{attempt_id}/complete", headers=auth_headers)

    assert done.status_code == 200, done.text
    assert await _tally(db_session) == (5, 2)


async def test_an_expired_attempt_counts_on_the_day_it_ended(
    async_client, auth_headers, db_session, lesson
):
    attempt_id = (await _start(async_client, auth_headers, lesson.id))["attempt_id"]
    await _answer(async_client, auth_headers, attempt_id, 0, "am")
    attempt = await db_session.scalar(select(LessonAttempt))
    await db_session.refresh(attempt)
    attempt.started_at = datetime.now(UTC) - RESUME_ATTEMPT_WITHIN - timedelta(days=5)
    await db_session.commit()

    fresh = await _start(async_client, auth_headers, lesson.id)

    assert fresh["attempt_id"] != attempt_id
    row = (await db_session.execute(select(SkillDailyStat))).scalar_one()
    assert (row.attempts, row.correct) == (1, 1)
    assert row.day < datetime.now(UTC).date() - timedelta(days=3)


async def test_a_failed_evidence_write_still_starts_the_new_attempt(
    async_client, auth_headers, db_session, lesson, monkeypatch
):
    attempt_id = (await _start(async_client, auth_headers, lesson.id))["attempt_id"]
    for i in (0, 1, 2):
        await _answer(async_client, auth_headers, attempt_id, i, "is")

    async def fails(db, user, results, *, day=None):
        await db.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(exercise_evidence, "record_exercise_results_for_user", fails)
    fresh = await _start(async_client, auth_headers, lesson.id)

    assert fresh["attempt_id"] != attempt_id
    assert fresh["total_questions"] == 5


def test_an_attempt_is_closed_in_one_place():
    assert inspect.getsource(learning).count(".finished_at = ") == 1


async def test_a_hinted_correct_answer_is_weaker_mastery_and_no_skill_evidence(
    async_client, auth_headers, db_session, lesson
):
    attempt_id = (await _start(async_client, auth_headers, lesson.id))["attempt_id"]
    await _hint(async_client, auth_headers, attempt_id, 1)
    await _hint(async_client, auth_headers, attempt_id, 3)
    for i, answer in enumerate(["am", "am", "is", "is"]):
        await _answer(async_client, auth_headers, attempt_id, i, answer)
    done = await async_client.post(f"{API}/attempts/{attempt_id}/complete", headers=auth_headers)
    assert done.status_code == 200, done.text

    mastery = dict((await db_session.execute(
        select(LearnerConceptState.concept_id, LearnerConceptState.mastery_probability)
    )).all())
    assert 0.5 < mastery["grammar:c1"] < mastery["grammar:c0"]
    assert mastery["grammar:c3"] == pytest.approx(mastery["grammar:c2"])  # a wrong one counts in full
    # Still an attempt (effort, quests), never a correct answer or a scored exercise.
    assert await _tally(db_session) == (4, 1)
    score = (await db_session.execute(select(UserSkillScore))).scalar_one()
    assert (score.exercises_completed, score.correct_exercises) == (3, 1)


async def test_an_attempt_answered_only_with_hints_is_no_skill_evidence(
    async_client, auth_headers, db_session, lesson
):
    attempt_id = (await _start(async_client, auth_headers, lesson.id))["attempt_id"]
    await _hint(async_client, auth_headers, attempt_id, 0)
    await _answer(async_client, auth_headers, attempt_id, 0, "am")
    done = await async_client.post(f"{API}/attempts/{attempt_id}/complete", headers=auth_headers)

    assert done.status_code == 200, done.text
    assert await _tally(db_session) == (1, 0)
    assert (await db_session.scalar(select(func.count()).select_from(UserSkillScore))) == 0


@pytest.mark.parametrize("question_format", ["true_false", "multiple_choice", "fill_blank"])
async def test_a_hint_weakens_every_format(db_session, test_user, question_format):
    async def step(name: str, hinted: bool) -> float:
        state = await record_concept_observation(
            db_session, user_id=test_user.id, concept_id=f"grammar:{name}", outcome="correct",
            confidence=0.8, source="lesson_answer", question_format=question_format, hinted=hinted,
        )
        return state.mastery_probability

    plain, hinted = await step("plain", False), await step("hinted", True)
    true_false = await record_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:tf", outcome="correct",
        confidence=0.8, source="lesson_answer", question_format="true_false",
    )
    assert hinted < plain
    assert hinted <= true_false.mastery_probability
    assert FORMAT_CONFIDENCE["true_false"] == 0.45
