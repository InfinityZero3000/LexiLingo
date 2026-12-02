"""A learner sees the answer only after answering (2026-12-02: F12 showed it)."""

import hashlib
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.ai_service_client import AIServiceClient
from app.models.course import Lesson
from app.models.partner import PartnerApiKey
from app.routes.learning import _unaligned_options
from app.models.progress import LessonAttempt

EXERCISES = [
    {"id": "mc", "type": "multiple_choice", "ui_type": "multiple_choice",
     "question": "Good morning?", "options": ["Chào buổi sáng", "Tạm biệt"],
     "correct_answer": "Chào buổi sáng", "explanation": "Morning greeting."},
    {"id": "dict", "type": "fill_blank", "ui_type": "dictation",
     "question": "Type what you hear", "correct_answer": "Nice to meet you"},
    {"id": "say", "type": "speaking", "ui_type": "speaking_repeat",
     "question": "Repeat", "correct_answer": "Hello there"},
    {"id": "pairs", "type": "matching", "ui_type": "match_word_to_meaning",
     "question": "Match", "options": ["a", "b", "c", "d", "1", "2", "3", "4"],
     "correct_answer": "a:1, b:2, c:3, d:4", "explanation": "a is 1."},
]


@pytest.fixture
async def lesson_with_answers(db_session: AsyncSession, test_lesson: Lesson) -> Lesson:
    test_lesson.content = {"exercises": EXERCISES}
    await db_session.commit()
    return test_lesson


@pytest.mark.asyncio
class TestAnswerSecrecy:
    async def test_content_carries_no_answer(
        self, async_client: AsyncClient, auth_headers: dict, lesson_with_answers: Lesson
    ):
        resp = await async_client.get(
            f"/api/v1/learning/lessons/{lesson_with_answers.id}/content", headers=auth_headers
        )
        assert resp.status_code == 200
        body = resp.text
        assert "Nice to meet you" not in body
        assert "Morning greeting." not in body
        assert "is_correct" not in body
        by_id = {ex["id"]: ex for ex in resp.json()["data"]["exercises"]}
        assert by_id["mc"]["correct_answer"] == ""
        assert sorted(o["text"] for o in by_id["mc"]["options"]) == ["Chào buổi sáng", "Tạm biệt"]
        # Heard, so its audio comes from the server instead of the text.
        assert by_id["dict"]["audio_url"] == (
            f"/learning/lessons/{lesson_with_answers.id}/exercises/dict/audio"
        )
        # Read aloud by the learner: the sentence is the prompt.
        assert by_id["say"]["correct_answer"] == "Hello there"

    async def test_audio_is_synthesised_on_the_server(
        self, async_client: AsyncClient, auth_headers: dict, lesson_with_answers: Lesson
    ):
        with patch.object(
            AIServiceClient, "synthesize_speech", autospec=True,
            return_value=(b"RIFFwav", "audio/wav"),
        ) as tts:
            resp = await async_client.get(
                f"/api/v1/learning/lessons/{lesson_with_answers.id}/exercises/dict/audio",
                headers=auth_headers,
            )
            other = await async_client.get(
                f"/api/v1/learning/lessons/{lesson_with_answers.id}/exercises/mc/audio",
                headers=auth_headers,
            )
        assert resp.status_code == 200
        assert resp.content == b"RIFFwav"
        assert tts.call_args.kwargs["text"] == "Nice to meet you"
        # Only heard-answer exercises: anything else would be a text oracle.
        assert other.status_code == 404

    async def test_answer_and_explanation_arrive_after_answering(
        self,
        async_client: AsyncClient,
        auth_headers: dict,
        lesson_with_answers: Lesson,
        test_lesson_attempt: LessonAttempt,
    ):
        resp = await async_client.post(
            f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
            json={"question_id": "mc", "question_type": "multiple_choice",
                  "user_answer": "Chào buổi sáng", "time_spent_ms": 4000},
            headers=auth_headers,
        )
        data = resp.json()["data"]
        assert data["is_correct"] is True
        assert data["correct_answer"] == "Chào buổi sáng"
        assert data["explanation"] == "Morning greeting."


def test_pair_options_lose_their_alignment_but_keep_their_halves():
    texts = ["a", "b", "c", "d", "e", "1", "2", "3", "4", "5"]
    out = _unaligned_options("match_word_to_meaning", texts, "lesson:ex")
    assert out == _unaligned_options("match_word_to_meaning", texts, "lesson:ex")
    assert sorted(out[:5]) == texts[:5] and sorted(out[5:]) == texts[5:]
    aligned = sum(texts.index(out[5 + i]) - 5 == texts.index(out[i]) for i in range(5))
    assert aligned < 5


def test_a_word_bank_is_never_sent_in_sentence_order():
    words = ["she", "reads", "every", "day"]
    for seed in range(50):
        assert _unaligned_options("arrange_the_sentence", words, str(seed)) != words


def test_true_or_false_keeps_its_order():
    assert _unaligned_options("true_or_false", ["True", "False"], "x") == ["True", "False"]


@pytest.mark.asyncio
class TestLessonContextRoute:
    async def test_context_carries_no_explanation_or_aligned_pairs(
        self, async_client: AsyncClient, auth_headers: dict, lesson_with_answers: Lesson
    ):
        resp = await async_client.get(
            f"/api/v1/learning/lessons/{lesson_with_answers.id}/context", headers=auth_headers
        )
        assert resp.status_code == 200
        assert "Morning greeting." not in resp.text and "a is 1." not in resp.text
        assert "correct_answer" not in resp.text
        pairs = next(e for e in resp.json()["data"]["content"]["exercises"] if e["id"] == "pairs")
        assert pairs["options"] == _unaligned_options(
            "match_word_to_meaning", ["a", "b", "c", "d", "1", "2", "3", "4"],
            f"{lesson_with_answers.id}:pairs",
        )

    async def test_partner_content_works_without_a_learner(
        self, async_client: AsyncClient, db_session: AsyncSession, lesson_with_answers: Lesson
    ):
        db_session.add(PartnerApiKey(
            key_id="answer-secrecy", owner="test", scope="read",
            key_hash=hashlib.sha256(b"llk_answer_secrecy").hexdigest(),
        ))
        await db_session.commit()
        resp = await async_client.get(
            f"/api/v1/integrations/lessons/{lesson_with_answers.id}/content",
            headers={"X-LexiLingo-API-Key": "llk_answer_secrecy"},
        )
        assert resp.status_code == 200
        assert "Nice to meet you" not in resp.text
