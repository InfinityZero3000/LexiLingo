"""
Tests for Learning Session Routes
Testing lesson start, answer submission, and lesson completion
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import UTC, datetime, timedelta, timezone

from app.models.course import Course, Unit, Lesson
from app.models.games import XPTransaction
from app.models.user import User
from app.models.progress import LessonAttempt, UserProgress, Streak
from app.routes.learning import _answers_match, _speaking_answers_match


def test_speaking_answer_match_allows_minor_stt_difference():
    assert _speaking_answers_match(
        "Could you please speak more slow",
        "Could you please speak more slowly",
    )


def test_speaking_answer_match_rejects_different_sentence():
    assert not _speaking_answers_match(
        "What time does the train leave",
        "Could you please speak more slowly",
    )


def test_answer_match_applies_fuzzy_threshold_only_to_speaking_ui():
    transcript = "Could you please speak more slow"
    target = "Could you please speak more slowly"

    assert _answers_match(
        transcript,
        target,
        "translation",
        "speaking_repeat",
    )
    assert not _answers_match(transcript, target, "translation")


@pytest.mark.asyncio
class TestLearningSession:
    """Test learning session endpoints"""
    
    async def test_start_lesson_success(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson: Lesson
    ):
        """Test starting a new lesson"""
        response = await async_client.post(
            f"/api/v1/learning/lessons/{test_lesson.id}/start",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        
        attempt_data = data["data"]
        assert "attempt_id" in attempt_data
        assert attempt_data["lesson_id"] == str(test_lesson.id)
        assert attempt_data["lives_remaining"] == 3
        assert attempt_data["hints_available"] == 3
        assert attempt_data["total_questions"] == len(test_lesson.content["exercises"])
    
    async def test_start_lesson_resume_existing(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson: Lesson
    ):
        """Test resuming an existing incomplete attempt"""
        # Create existing attempt
        existing_attempt = LessonAttempt(
            user_id=test_user.id,
            lesson_id=test_lesson.id,
            started_at=datetime.now(UTC),
            total_questions=10,
            lives_remaining=2,
            hints_used=1,
            passed=False,
            score=0,
            xp_earned=0,
            time_spent_ms=0,
            correct_answers=0
        )
        db_session.add(existing_attempt)
        await db_session.commit()
        
        # Start lesson again
        response = await async_client.post(
            f"/api/v1/learning/lessons/{test_lesson.id}/start",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["message"] == "Resumed lesson"
        assert data["data"]["attempt_id"] == str(existing_attempt.id)
        assert data["data"]["lives_remaining"] == 2
        assert data["data"]["hints_available"] == 2  # 3 - 1 used
    
    async def test_resume_lists_the_questions_already_graded(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson: Lesson,
    ):
        """A client that restarts at question 1 must know which ones are done: the
        server grades each question once, so re-asking returns the old verdict."""
        from app.models.progress import QuestionAttempt

        first_id = test_lesson.content["exercises"][0]["id"]
        attempt = LessonAttempt(
            user_id=test_user.id, lesson_id=test_lesson.id,
            started_at=datetime.now(UTC), total_questions=2, lives_remaining=1,
            hints_used=0, passed=False, score=0, xp_earned=0, time_spent_ms=0,
            correct_answers=0,
        )
        db_session.add(attempt)
        await db_session.flush()
        db_session.add(QuestionAttempt(
            lesson_attempt_id=attempt.id, question_id=first_id,
            question_type="multiple_choice", user_answer="Advanced vocabulary",
            is_correct=False, time_spent_ms=1000,
        ))
        await db_session.commit()

        response = await async_client.post(
            f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers
        )

        data = response.json()["data"]
        assert data["answered_question_ids"] == [first_id]
        assert data["lives_remaining"] == 1

    async def test_fresh_start_has_no_answered_questions(
        self,
        async_client: AsyncClient,
        auth_headers: dict,
        test_lesson: Lesson,
    ):
        response = await async_client.post(
            f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers
        )
        assert response.json()["data"]["answered_question_ids"] == []

    async def test_start_lesson_not_found(
        self,
        async_client: AsyncClient,
        auth_headers: dict
    ):
        """Test starting non-existent lesson"""
        fake_id = "00000000-0000-0000-0000-000000000000"
        response = await async_client.post(
            f"/api/v1/learning/lessons/{fake_id}/start",
            headers=auth_headers
        )
        
        assert response.status_code == 404

    async def test_start_lesson_missing_exercises_rejected_in_production(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_course: Course,
        test_unit: Unit,
        monkeypatch,
    ):
        """Production should not silently serve demo exercises for empty lessons."""
        lesson = Lesson(
            course_id=test_course.id,
            unit_id=test_unit.id,
            title="Empty Lesson",
            description="Missing content",
            order_index=99,
            lesson_type="vocabulary",
            content={},
        )
        db_session.add(lesson)
        await db_session.commit()
        await db_session.refresh(lesson)
        monkeypatch.setattr("app.routes.learning.settings.APP_ENV", "production")

        response = await async_client.post(
            f"/api/v1/learning/lessons/{lesson.id}/start",
            headers=auth_headers,
        )

        assert response.status_code == 409

    async def test_get_lesson_content_preserves_outcome_and_exercise_phase(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_lesson: Lesson,
    ):
        test_lesson.outcome = "Can order a meal politely"
        test_lesson.content = {
            "exercises": [
                {
                    "id": "phase-exercise",
                    "type": "multiple_choice",
                    "ui_type": "multiple_choice",
                    "phase": "pre_task",
                    "question": "What would you like?",
                    "options": ["Soup", "Receipt"],
                    "correct_answer": "Soup",
                }
            ]
        }
        await db_session.commit()

        response = await async_client.get(
            f"/api/v1/learning/lessons/{test_lesson.id}/content",
            headers=auth_headers,
        )

        assert response.status_code == 200
        content = response.json()["data"]
        assert content["outcome"] == "Can order a meal politely"
        assert content["exercises"][0]["phase"] == "pre_task"
    
    async def test_submit_answer_correct(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson_attempt: LessonAttempt
    ):
        """Test submitting a correct answer"""
        request_data = {
            "question_id": "00000000-0000-0000-0000-000000000001",
            "question_type": "multiple_choice",
            "user_answer": "Grammar fundamentals",
            "time_spent_ms": 5000,
            "hint_used": False,
            "confidence_score": 0.9
        }
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
            json=request_data,
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        
        answer_data = data["data"]
        assert answer_data["is_correct"] is True
        assert answer_data["xp_earned"] >= 0
        assert answer_data["lives_remaining"] == 3  # No lives lost
        assert answer_data["current_score"] >= 0
    
    async def test_submit_answer_wrong_loses_life(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_lesson_attempt: LessonAttempt
    ):
        """Test submitting wrong answer loses a life"""
        request_data = {
            "question_id": "00000000-0000-0000-0000-000000000002",
            "question_type": "fill_blank",
            "user_answer": "wrong_answer",
            "time_spent_ms": 3000,
            "hint_used": False
        }
        
        initial_lives = test_lesson_attempt.lives_remaining
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
            json=request_data,
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["is_correct"] is False
        assert data["lives_remaining"] == initial_lives - 1
        assert data["xp_earned"] == 0
        await db_session.refresh(test_lesson_attempt)
        assert test_lesson_attempt.lives_remaining == initial_lives - 1
    
    async def test_submit_answer_with_hint(
        self,
        async_client: AsyncClient,
        auth_headers: dict,
        db_session: AsyncSession,
        test_lesson_attempt: LessonAttempt
    ):
        """A hint_used claim alone spends no hint: hints are bought through
        /hint, and the XP penalty follows that record (test_lesson_hints.py)."""
        test_lesson_attempt.started_at = datetime.now(timezone.utc) - timedelta(seconds=20)
        await db_session.commit()
        request_data = {
            "question_id": "00000000-0000-0000-0000-000000000002",
            "question_type": "translation",
            "user_answer": "am",
            "time_spent_ms": 10000,
            "hint_used": True
        }
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
            json=request_data,
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["hints_remaining"] == 3
        assert data["data"]["is_correct"] is True
        assert data["data"]["xp_earned"] == 10
    
    async def test_complete_lesson_passed(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson_attempt: LessonAttempt
    ):
        """Test completing a lesson with passing score"""
        # Set up attempt to have passing score
        test_lesson_attempt.score = 85.0
        test_lesson_attempt.correct_answers = 8
        test_lesson_attempt.wrong_answers = 2
        test_lesson_attempt.xp_earned = 80
        await db_session.commit()
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        
        complete_data = data["data"]
        assert complete_data["passed"] is True
        assert complete_data["final_score"] == 85.0
        assert complete_data["stars_earned"] >= 2  # 80-89% = 2 stars
        assert complete_data["total_xp_earned"] == 80
    
    async def test_complete_lesson_failed(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_lesson_attempt: LessonAttempt
    ):
        """Test completing a lesson with failing score"""
        # Set up attempt to have failing score
        test_lesson_attempt.score = 50.0
        test_lesson_attempt.correct_answers = 5
        test_lesson_attempt.wrong_answers = 5
        await db_session.commit()
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        
        complete_data = data["data"]
        assert complete_data["passed"] is False
        assert complete_data["stars_earned"] == 0
        assert "Keep practicing" in data["message"]
    
    async def test_complete_lesson_updates_progress(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson_attempt: LessonAttempt
    ):
        """Test that completing lesson updates UserProgress"""
        test_lesson_attempt.score = 90.0
        test_lesson_attempt.xp_earned = 100
        await db_session.commit()
        
        response = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        
        # Check UserProgress was created/updated
        from sqlalchemy import select
        from app.models.progress import UserProgress
        
        result = await db_session.execute(
            select(UserProgress).where(
                UserProgress.user_id == test_user.id,
                UserProgress.lesson_id == test_lesson_attempt.lesson_id
            )
        )
        progress = result.scalar_one_or_none()
        
        assert progress is not None
        assert progress.status == "completed"
        assert progress.score == 90
    
    async def test_complete_lesson_is_idempotent(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_lesson_attempt: LessonAttempt,
    ):
        """A second complete replays the stored result and awards nothing."""
        test_lesson_attempt.score = 90
        test_lesson_attempt.xp_earned = 80
        await db_session.commit()
        url = f"/api/v1/learning/attempts/{test_lesson_attempt.id}/complete"

        first = await async_client.post(url, headers=auth_headers)
        assert first.status_code == 200
        await db_session.refresh(test_user)
        xp_after_first = test_user.total_xp
        tx_count = await db_session.scalar(select(func.count(XPTransaction.id)))

        second = await async_client.post(url, headers=auth_headers)

        assert second.status_code == 200
        data = second.json()["data"]
        assert data["total_xp_earned"] == first.json()["data"]["total_xp_earned"] == 80
        assert data["final_score"] == 90
        assert data["stars_earned"] == 3
        assert data["achievements_unlocked"] == []
        await db_session.refresh(test_user)
        assert test_user.total_xp == xp_after_first
        assert await db_session.scalar(select(func.count(XPTransaction.id))) == tx_count

    async def test_complete_unknown_attempt_is_404(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
    ):
        import uuid

        response = await async_client.post(
            f"/api/v1/learning/attempts/{uuid.uuid4()}/complete",
            headers=auth_headers,
        )

        assert response.status_code == 404


@pytest.mark.asyncio
class TestCourseRoadmap:
    """Test course roadmap visualization endpoint"""
    
    async def test_get_roadmap_success(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_course_with_units: Course
    ):
        """Test getting course roadmap"""
        response = await async_client.get(
            f"/api/v1/learning/courses/{test_course_with_units.id}/roadmap",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        
        roadmap = data["data"]
        assert roadmap["course_id"] == str(test_course_with_units.id)
        assert roadmap["course_title"] == test_course_with_units.title
        assert "units" in roadmap
        assert len(roadmap["units"]) > 0
    
    async def test_roadmap_unit_structure(
        self,
        async_client: AsyncClient,
        auth_headers: dict,
        test_course_with_units: Course
    ):
        """Test roadmap has correct unit structure"""
        response = await async_client.get(
            f"/api/v1/learning/courses/{test_course_with_units.id}/roadmap",
            headers=auth_headers
        )
        
        assert response.status_code == 200
        roadmap = response.json()["data"]
        
        first_unit = roadmap["units"][0]
        assert "unit_id" in first_unit
        assert "unit_number" in first_unit
        assert "title" in first_unit
        assert "lessons" in first_unit
        assert isinstance(first_unit["lessons"], list)

    async def test_roadmap_numbers_follow_sorted_display_order(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_course_with_units: Course
    ):
        """Display numbers are one-based ordinals, not stored indexes."""
        units_result = await db_session.execute(
            select(Unit)
            .where(Unit.course_id == test_course_with_units.id)
            .order_by(Unit.order_index)
        )
        units = list(units_result.scalars().all())

        for unit, order_index in zip(units, [10, 20, 30]):
            unit.order_index = order_index
            lessons_result = await db_session.execute(
                select(Lesson)
                .where(Lesson.unit_id == unit.id)
                .order_by(Lesson.order_index)
            )
            lessons = list(lessons_result.scalars().all())
            for lesson, lesson_order_index in zip(lessons, [5, 9]):
                lesson.order_index = lesson_order_index

        await db_session.commit()

        response = await async_client.get(
            f"/api/v1/learning/courses/{test_course_with_units.id}/roadmap",
            headers=auth_headers
        )

        assert response.status_code == 200
        units_data = response.json()["data"]["units"]
        assert [unit["unit_number"] for unit in units_data] == [1, 2, 3]
        assert [unit["title"] for unit in units_data] == [
            "Unit 1",
            "Unit 2",
            "Unit 3",
        ]
        for unit_data in units_data:
            assert [
                lesson["lesson_number"] for lesson in unit_data["lessons"]
            ] == [1, 2]
            # One chain across the whole course: only the very first lesson is open.
            first = unit_data is units_data[0]
            assert unit_data["lessons"][0]["is_locked"] is (not first)
            assert unit_data["lessons"][1]["is_locked"] is True

    async def test_roadmap_lesson_lock_state(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_course_with_units: Course
    ):
        """Test that lessons show correct lock state"""
        response = await async_client.get(
            f"/api/v1/learning/courses/{test_course_with_units.id}/roadmap",
            headers=auth_headers
        )
        
        roadmap = response.json()["data"]
        first_unit = roadmap["units"][0]
        first_lesson = first_unit["lessons"][0]
        
        # First lesson should not be locked
        assert first_lesson["is_locked"] is False
        
        # If there's a second lesson, it might be locked
        if len(first_unit["lessons"]) > 1:
            second_lesson = first_unit["lessons"][1]
            # Should be locked if first lesson not completed
            # (depends on test data setup)
            assert "is_locked" in second_lesson
    
    async def test_roadmap_hides_lessons_without_exercises(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_course_with_units: Course,
    ):
        """Unplayable lessons must not appear — they'd dead-end the unlock chain."""
        unit_result = await db_session.execute(
            select(Unit)
            .where(Unit.course_id == test_course_with_units.id)
            .order_by(Unit.order_index)
        )
        first_unit = unit_result.scalars().first()
        db_session.add(
            Lesson(
                course_id=test_course_with_units.id,
                unit_id=first_unit.id,
                title="Unauthored Lesson",
                order_index=99,
                lesson_type="lesson",
                content={"exercises": []},
            )
        )
        await db_session.commit()

        response = await async_client.get(
            f"/api/v1/learning/courses/{test_course_with_units.id}/roadmap",
            headers=auth_headers,
        )

        assert response.status_code == 200
        roadmap = response.json()["data"]
        titles = [
            lesson["title"]
            for unit in roadmap["units"]
            for lesson in unit["lessons"]
        ]
        assert "Unauthored Lesson" not in titles
        assert roadmap["total_lessons"] == len(titles)

    async def test_roadmap_not_found(
        self,
        async_client: AsyncClient,
        auth_headers: dict
    ):
        """Test roadmap for non-existent course"""
        fake_id = "00000000-0000-0000-0000-000000000000"
        response = await async_client.get(
            f"/api/v1/learning/courses/{fake_id}/roadmap",
            headers=auth_headers
        )
        
        assert response.status_code == 404


def test_lesson_complete_response_accepts_achievement_ids():
    """Regression: completing a lesson 500'd whenever achievements unlocked.

    check_achievements_for_user returns dicts; LessonCompleteResponse and the
    Flutter model both want bare ids. Only a learner who actually unlocked
    something hit it, so a fresh test user never reproduced the bug.
    """
    import uuid

    import pytest
    from pydantic import ValidationError

    from app.schemas.progress import LessonCompleteResponse

    rich = {"id": str(uuid.uuid4()), "name": "First Lesson", "badge_icon": "star"}
    base = dict(
        attempt_id=uuid.uuid4(), passed=True, final_score=100.0, pass_threshold=80, total_xp_earned=12,
        time_spent_seconds=9, accuracy=100.0, stars_earned=3, next_lesson_unlocked=None,
        total_questions=5, correct_answers=5, wrong_answers=0, hints_used=0,
    )

    with pytest.raises(ValidationError):
        LessonCompleteResponse(**base, achievements_unlocked=[rich])

    resp = LessonCompleteResponse(**base, achievements_unlocked=[rich["id"]])
    assert str(resp.achievements_unlocked[0]) == rich["id"]


@pytest.mark.asyncio
class TestProgressAgreesAcrossScreens:
    """Roadmap, course detail and the enrolled list must report one progress."""

    async def test_completing_a_lesson_moves_every_screen(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict,
        test_user: User,
        test_course_with_units: Course,
    ):
        test_course_with_units.level = "A1"
        lesson = (
            await db_session.execute(
                select(Lesson)
                .join(Unit, Unit.id == Lesson.unit_id)
                .where(Unit.course_id == test_course_with_units.id)
                .order_by(Unit.order_index, Lesson.order_index)
            )
        ).scalars().first()
        attempt = LessonAttempt(
            user_id=test_user.id,
            lesson_id=lesson.id,
            started_at=datetime.now(UTC),
            total_questions=1,
            score=90.0,
        )
        db_session.add(attempt)
        await db_session.commit()

        done = await async_client.post(
            f"/api/v1/learning/attempts/{attempt.id}/complete", headers=auth_headers
        )
        assert done.status_code == 200

        course_id = test_course_with_units.id
        roadmap = (
            await async_client.get(
                f"/api/v1/learning/courses/{course_id}/roadmap", headers=auth_headers
            )
        ).json()["data"]
        detail = (
            await async_client.get(f"/api/v1/courses/{course_id}", headers=auth_headers)
        ).json()["data"]
        enrolled = (
            await async_client.get("/api/v1/courses/enrolled", headers=auth_headers)
        ).json()["data"]

        expected = 100 / 6
        assert roadmap["completed_lessons"] == 1
        assert roadmap["completion_percentage"] == pytest.approx(expected)
        assert detail["user_progress"] == pytest.approx(expected)
        assert [c["user_progress"] for c in enrolled if c["id"] == str(course_id)] == [
            pytest.approx(expected)
        ]
        shown = [l for u in detail["units"] for l in u["lessons"]]
        assert [l["is_completed"] for l in shown].count(True) == 1

    async def test_a_late_pass_still_counts_when_the_best_score_was_higher(
        self,
        db_session: AsyncSession,
        test_user: User,
        test_lesson: Lesson,
    ):
        from app.crud.progress import ProgressCRUD

        uid, lid = str(test_user.id), str(test_lesson.id)
        await ProgressCRUD.mark_lesson_complete(db_session, uid, lid, 75.0, 90.0)
        completion, xp = await ProgressCRUD.mark_lesson_complete(
            db_session, uid, lid, 70.0, 60.0
        )
        assert completion.is_passed is True
        assert completion.best_score == 75.0
        assert xp == (test_lesson.xp_reward or 0)
