"""News and Book quizzes are graded on the server; the key never ships first."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.games import XPTransaction
from app.models.user import User

ARTICLE = {
    "title": "Solar Panels Power School",
    "description": "A rural school now runs on solar energy.",
    "content": "The school installed panels last year. Students study renewable energy. "
               "Electricity costs fell sharply.",
}


async def _news_quiz(client: AsyncClient, headers: dict) -> dict:
    resp = await client.get("/api/v1/news/abc123/quiz", params=ARTICLE, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["quiz"]


async def _right_answers(client, headers, quiz) -> dict[str, int]:
    """Learn the key the only legitimate way: answer, read the graded result."""
    key = {}
    for q in quiz["questions"]:
        r = await client.post("/api/v1/content-quiz/answer", headers=headers, json={
            "quiz_key": quiz["quiz_key"], "question_id": str(q["id"]), "selected_index": 0,
        })
        key[str(q["id"])] = r.json()["correct_index"]
    return key


@pytest.mark.asyncio
class TestContentQuiz:
    async def test_the_quiz_ships_without_its_key(self, async_client, auth_headers):
        quiz = await _news_quiz(async_client, auth_headers)
        assert quiz["quiz_key"].startswith("news:quiz:v4:abc123:ctx:")
        assert "award" not in quiz
        for q in quiz["questions"]:
            assert "correct_index" not in q and "explanation" not in q

    async def test_the_right_option_is_not_always_first(self, async_client, auth_headers):
        quiz = await _news_quiz(async_client, auth_headers)
        key = await _right_answers(async_client, auth_headers, quiz)
        assert key != {"1": 0, "2": 1, "3": 2, "4": 0, "5": 3}

    async def test_the_first_answer_is_the_one_graded(self, async_client, auth_headers):
        quiz = await _news_quiz(async_client, auth_headers)
        q = quiz["questions"][0]
        body = {"quiz_key": quiz["quiz_key"], "question_id": str(q["id"])}
        first = await async_client.post("/api/v1/content-quiz/answer", headers=auth_headers,
                                        json={**body, "selected_index": 0})
        right = first.json()["correct_index"]
        again = await async_client.post("/api/v1/content-quiz/answer", headers=auth_headers,
                                        json={**body, "selected_index": right})
        assert again.json()["selected_index"] == 0
        assert again.json()["correct"] is (right == 0)

    async def test_an_option_that_does_not_exist_reveals_nothing(self, async_client, auth_headers):
        quiz = await _news_quiz(async_client, auth_headers)
        q = quiz["questions"][0]
        resp = await async_client.post("/api/v1/content-quiz/answer", headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"], "question_id": str(q["id"]), "selected_index": 9,
        })
        assert resp.status_code == 422
        assert "correct_index" not in resp.text

    async def test_quizzes_share_the_content_budget(
        self, async_client, auth_headers, db_session: AsyncSession, test_user: User
    ):
        # Quiz ids come from the client, so a farmed run of fake articles must
        # stop at reading speed like any other content award.
        from datetime import datetime, timezone
        for i in range(4):
            db_session.add(XPTransaction(
                user_id=test_user.id, source="news", source_id=f"read:a:{i}", amount=5,
                base_amount=5, created_at=datetime.now(timezone.utc),
            ))
        await db_session.commit()
        quiz = await _news_quiz(async_client, auth_headers)
        key = await _right_answers(async_client, auth_headers, quiz)
        done = await async_client.post("/api/v1/content-quiz/complete", headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"], "answers": key,
        })
        assert done.status_code == 200, done.text
        assert done.json()["score"] > 0
        assert (done.json()["xp_awarded"], done.json()["xp_reason"]) == (0, "content_budget")
        # Unpaid, but still a completed quiz for the quest and badge readers.
        unpaid = (await db_session.execute(select(XPTransaction.amount).where(
            XPTransaction.user_id == test_user.id, XPTransaction.source_detail == "news_quiz",
        ))).scalars().all()
        assert unpaid == [0]

    async def test_a_paid_quiz_uses_its_xp_of_the_reading_budget(
        self, async_client, auth_headers, db_session: AsyncSession, test_user: User
    ):
        from datetime import datetime, timezone
        # A 25 XP book quiz this window; the news quiz's XP comes out of the same 45.
        db_session.add(XPTransaction(
            user_id=test_user.id, source="book", source_id="quiz:b", amount=25,
            base_amount=25, created_at=datetime.now(timezone.utc),
        ))
        await db_session.commit()
        quiz = await _news_quiz(async_client, auth_headers)
        key = await _right_answers(async_client, auth_headers, quiz)
        done = await async_client.post("/api/v1/content-quiz/complete", headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"], "answers": key,
        })
        paid = done.json()["xp_awarded"]
        assert paid > 0
        accepted = 0
        for i in range(6):
            chunk = await async_client.post("/api/v1/xp/award", headers=auth_headers, json={
                "source": "news", "source_id": f"read:after-quiz:{i}", "base_xp": 5,
            })
            if chunk.status_code == 429:
                break
            assert chunk.status_code == 200, chunk.text
            accepted += 1
        # Two award slots remain; XP allows (45 - 25 - paid) // 5 chunks.
        assert accepted == min(2, (45 - 25 - paid) // 5)

    async def test_completing_pays_once_and_counts_for_the_quest(
        self, async_client, auth_headers, db_session: AsyncSession, test_user: User
    ):
        quiz = await _news_quiz(async_client, auth_headers)
        url = "/api/v1/content-quiz/complete"
        done = await async_client.post(url, headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"],
            "answers": {str(q["id"]): 1 for q in quiz["questions"]},
        })
        again = await async_client.post(url, headers=auth_headers, json={"quiz_key": quiz["quiz_key"]})
        data = done.json()
        assert data["total"] == 5 and len(data["results"]) == 5
        assert again.json()["already_completed"] is True
        assert again.json()["score"] == data["score"]
        rows = (await db_session.execute(select(XPTransaction).where(
            XPTransaction.user_id == test_user.id, XPTransaction.source_detail == "news_quiz",
        ))).scalars().all()
        assert len(rows) == (1 if data["score"] else 0)
        assert data["xp_awarded"] == sum(r.amount for r in rows)

    async def test_a_failed_evidence_write_still_reports_the_xp_paid(
        self, async_client, auth_headers, db_session: AsyncSession, test_user: User, monkeypatch
    ):
        """The rollback expires the attempt; the response must read it again, not 500."""
        from sqlalchemy import text

        from app.services import exercise_evidence

        async def fails(db, user, results, *, day=None):
            await db.execute(text("SELECT 1 / 0"))

        monkeypatch.setattr(exercise_evidence, "record_exercise_results_for_user", fails)
        quiz = await _news_quiz(async_client, auth_headers)
        key = await _right_answers(async_client, auth_headers, quiz)
        done = await async_client.post("/api/v1/content-quiz/complete", headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"], "answers": key,
        })
        assert done.status_code == 200, done.text
        rows = (await db_session.execute(select(XPTransaction).where(
            XPTransaction.user_id == test_user.id, XPTransaction.source_detail == "news_quiz",
        ))).scalars().all()
        assert done.json()["xp_awarded"] == sum(r.amount for r in rows) > 0

    async def test_a_book_section_is_graded_answer_by_answer(self, async_client, auth_headers):
        resp = await async_client.get("/api/v1/books/gutenberg-11/quiz", headers=auth_headers, params={
            "chapter": "2", "book_title": "Alice", "chapter_text": "Alice followed a rabbit.",
        })
        quiz = resp.json()
        assert all("correct_index" not in q for q in quiz["questions"])
        key = await _right_answers(async_client, auth_headers, quiz)
        assert len(key) == 3
        done = await async_client.post("/api/v1/content-quiz/complete", headers=auth_headers,
                                       json={"quiz_key": quiz["quiz_key"]})
        assert done.json()["score"] == sum(v == 0 for v in key.values())

    async def test_the_app_cannot_claim_quiz_xp_itself(self, async_client, auth_headers):
        resp = await async_client.post("/api/v1/xp/award", headers=auth_headers, json={
            "source": "news", "base_xp": 15, "source_detail": "news_quiz",
        })
        assert resp.status_code == 422

    async def test_an_unknown_key_is_refused(self, async_client, auth_headers):
        resp = await async_client.post("/api/v1/content-quiz/answer", headers=auth_headers, json={
            "quiz_key": "games:anything", "question_id": "1", "selected_index": 0,
        })
        assert resp.status_code == 404


class TestContentQuizIsActivityNotEvidence:
    """Template quizzes are not calibrated items: attempts count, scores do not move."""

    def test_quiz_types_are_not_objective_evidence(self):
        from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType
        from app.services.proficiency_service import is_objective_evidence

        for exercise_type in ("news_quiz", "book_quiz"):
            result = ExerciseResult(
                exercise_type=exercise_type, skill=SkillType.READING,
                difficulty_level=ProficiencyLevel.C2, is_correct=True, score=100.0,
            )
            assert not is_objective_evidence(result)

    @pytest.mark.asyncio
    async def test_completion_is_activity_only_and_ignores_a_client_level(
        self, async_client, auth_headers, db_session: AsyncSession, test_user: User
    ):
        from datetime import datetime, timezone

        from app.models.learner_error import LearnerError
        from app.models.learner_state import LearnerConceptState
        from app.models.proficiency import (
            ExerciseAttempt, SkillDailyStat, UserProficiencyProfile, UserSkillScore,
        )
        from app.routes.challenges import calculate_challenge_progress

        quiz = await _news_quiz(async_client, auth_headers)
        done = await async_client.post("/api/v1/content-quiz/complete", headers=auth_headers, json={
            "quiz_key": quiz["quiz_key"],
            "answers": {str(q["id"]): 0 for q in quiz["questions"]},
            "cefr_level": "C2",
        })
        assert done.status_code == 200, done.text
        results = done.json()["results"]
        # A wrong answer is what evidence would file as a learner_error.
        assert any(r["correct"] for r in results) and not all(r["correct"] for r in results)

        async def rows(model):
            return (await db_session.execute(
                select(model).where(model.user_id == test_user.id)
            )).scalars().all()

        profiles = await rows(UserProficiencyProfile)
        assert all((p.total_exercises_completed or 0) == 0 for p in profiles)
        scores = (await db_session.execute(
            select(UserSkillScore).join(UserProficiencyProfile)
            .where(UserProficiencyProfile.user_id == test_user.id)
        )).scalars().all()
        assert all((s.exercises_completed or 0) == 0 for s in scores)
        assert await rows(LearnerError) == []
        assert await rows(LearnerConceptState) == []
        assert await rows(ExerciseAttempt) == []
        stats = await rows(SkillDailyStat)
        assert sum(s.attempts for s in stats) == len(quiz["questions"])
        assert all(s.correct == 0 and s.score_sum == 0 for s in stats)

        today = datetime.now(timezone.utc).date()
        quest = {"id": "read_news", "category": "content", "target": 1}
        assert await calculate_challenge_progress(db_session, test_user.id, quest, today) == 1
