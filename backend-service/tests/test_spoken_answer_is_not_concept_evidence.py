"""A spoken repeat is a client transcript of a sentence on screen: no concept evidence."""

from types import SimpleNamespace

import pytest

from app.routes.learning import _validate_answer


def _lesson(ui_type: str, correct_answer: str, options: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        title="Lesson",
        content={
            "exercises": [
                {
                    "id": "q1",
                    "type": "fill_blank",
                    "ui_type": ui_type,
                    "question": "Say it",
                    "options": options or [],
                    "correct_answer": correct_answer,
                    "concept_id": "grammar:present_simple",
                }
            ]
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("ui_type", ["speaking_repeat", "pronunciation_practice"])
async def test_spoken_repeat_yields_no_concept_id(ui_type):
    is_correct, _, _, concept_id = await _validate_answer(
        lesson=_lesson(ui_type, "She goes to school"),
        question_id="q1",
        question_type="speaking",
        user_answer="She goes to school",
    )

    assert is_correct is True
    assert concept_id is None


@pytest.mark.asyncio
async def test_a_choice_answer_still_carries_its_concept_id():
    _, _, _, concept_id = await _validate_answer(
        lesson=_lesson("multiple_choice", "goes", ["go", "goes"]),
        question_id="q1",
        question_type="multiple_choice",
        user_answer="goes",
    )

    assert concept_id == "grammar:present_simple"
