"""The answer must fit the gap it fills — in the lesson editor, the generators
and the question bank, all through one rule (app/core/blank_contract.py)."""
import pytest
from pydantic import ValidationError

from app.core.blank_contract import blank_problems, normalize_gap_markers, question_bank_problems
from app.models.course import exercise_shape_problems
from app.schemas.content import QuestionCreate


def _gap(question, answer, ui_type="fill_in_the_blank", options=None):
    return {
        "id": "e1", "ui_type": ui_type, "question": question,
        "correct_answer": answer, "options": options,
    }


@pytest.mark.parametrize(
    "exercise",
    [
        _gap("Complete the sentence: 'We {blank} in a big city.'", "live"),
        _gap("She {blank} to work every day.", "goes"),
        _gap("I have {blank} apple.", "an"),
        _gap("They {blank} homework together.", "do"),
        _gap("He is {blank} a hurry.", "in"),
        _gap("A: Hi! B: {blank}", "Hello, how are you?", ui_type="dialogue_completion"),
        _gap("She {blank} to work.", "goes", options=["go", "goes", "went"]),
        _gap("Please {blank}.", "sit down"),
        _gap("I ___ coffee.", "drink", ui_type="multiple_choice", options=["drink", "drinks"]),
        _gap("If it ___, we ___ inside.", "rains, will stay", ui_type="multiple_choice",
             options=["rains, will stay", "rained, stay"]),
    ],
)
def test_answers_that_fit_their_gap_are_accepted(exercise):
    assert exercise_shape_problems(exercise) == []


@pytest.mark.parametrize(
    "exercise, expected",
    [
        (_gap("We ___ in a big city.", "live"), "underscores"),
        (_gap("We live in a big city.", "live"), "needs a {blank}"),
        (_gap("{blank} and {blank} are friends.", "Tom"), "2 gaps"),
        (_gap("We {blank} in a ___ city.", "live"), "2 gaps"),
        (_gap("We {blank} in a big city.", "We live in a big city."), "repeats the words"),
        (_gap("We {blank} in a big city.", "live in a"), "repeats the words"),
        (_gap("It is {blank}.", "very good.") , "punctuation"),
        (_gap("We {blank} in a big city.", "live ___"), "underscores"),
    ],
)
def test_answers_that_do_not_fit_are_named(exercise, expected):
    problems = exercise_shape_problems(exercise)
    assert any(expected in p for p in problems), problems


def test_normalize_turns_underscores_into_the_one_marker():
    assert normalize_gap_markers("We ___ in __ city") == "We {blank} in {blank} city"


def test_a_long_but_honest_gap_answer_is_not_refused():
    assert exercise_shape_problems(
        _gap("The library is open from {blank} on Saturdays.", "10 a.m. to 2 p.m.")
    ) == []


def test_game_fill_blank_bank_has_one_gap_and_a_listed_answer():
    from app.core.game_banks import FILL_BLANK_BANK

    bad = [
        row["sentence"]
        for rows in FILL_BLANK_BANK.values()
        for row in rows
        if row["sentence"].count("___") != 1 or row["correct_answer"] not in row["options"]
    ]
    assert bad == []


def test_sample_catalog_exercises_fit_their_gaps():
    from app.core.sample_data_catalog import SAMPLE_COURSES

    found = []

    def walk(node):
        if isinstance(node, dict):
            if "ui_type" in node and "question" in node:
                found.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(SAMPLE_COURSES)
    bad = [(e["question"], p) for e in found for p in exercise_shape_problems(e)]
    assert found and bad == []


def test_long_dialogue_reply_is_not_treated_as_a_gap_word():
    assert blank_problems("dialogue_completion", "A: Hi! B: {blank}", "I'd like a coffee, please, with milk.", []) == []


@pytest.mark.parametrize(
    "prompt, options, answer, expected",
    [
        ("I ___ and ___ tea.", None, None, "2 gaps"),
        ("If it ___, we ___ inside.", ["rains, will stay", "rained, stay"], "rains, will stay", None),
        ("She ___ to work.", ["go", "goes"], "went", "exactly one of the options"),
        ("She ___ to work.", ["go", "goes"], "goes", None),
        ("She ___ to work.", ["go", "goes"], 1, None),
    ],
)
def test_question_bank_rule(prompt, options, answer, expected):
    problems = question_bank_problems(prompt, "mcq", options, answer)
    if expected is None:
        assert problems == []
    else:
        assert any(expected in p for p in problems), problems


def test_creating_a_bank_question_with_a_stray_answer_is_a_422_style_error():
    with pytest.raises(ValidationError) as err:
        QuestionCreate(prompt="She ___ to work.", options=["go", "goes"], answer="went")
    assert "exactly one of the options" in str(err.value)
