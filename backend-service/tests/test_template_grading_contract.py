"""For every template: what its widget sends for the right answer is graded right,
and what it sends for a wrong one is graded wrong.

The payloads below are what each Flutter widget calls onAnswer with (option text,
typed text, "key:value" pairs joined by ", ", words joined by a space). Grading is
decided by the stored exercise, never by the question_type the client claims.
"""
import pytest

from app.models.course import base_type_for, exercise_shape_problems
from app.services.answer_matching import _answers_match, _normalize_answer


def grade(exercise: dict, sent: str, claimed_type: str | None = None) -> bool:
    ui_type = exercise["ui_type"]
    return _answers_match(
        sent,
        exercise["correct_answer"],
        base_type_for(ui_type) or claimed_type,
        ui_type,
        exercise["question"],
    )


CASES = [
    # (ui_type, exercise fields, right payloads, wrong payloads)
    ("multiple_choice", dict(options=["drunk", "drink", "drinking", "drinks"], correct_answer="drink"),
     ["drink"], ["drinks", "drunk", ""]),
    ("collocation_choice", dict(options=["make a decision", "do a decision"], correct_answer="make a decision"),
     ["make a decision"], ["do a decision"]),
    ("reading_comprehension", dict(options=["It rains.", "It snows."], correct_answer="It rains."),
     ["It rains."], ["It snows."]),
    ("listen_and_choose", dict(options=["ship", "sheep"], correct_answer="sheep"), ["sheep"], ["ship"]),
    ("translation_choice", dict(options=["Xin chào", "Tạm biệt"], correct_answer="Xin chào"),
     ["Xin chào", "Xin chào "], ["Tạm biệt"]),
    ("vocabulary_flashcard", dict(options=["a fruit", "a tool"], correct_answer="a fruit"), ["a fruit"], ["a tool"]),
    ("true_or_false", dict(options=["True", "False"], correct_answer="True"), ["True"], ["False"]),
    ("fill_in_the_blank", dict(options=[], correct_answer="live", question="We {blank} in a big city."),
     ["live", "Live", " live ", "live."], ["lives", "lived", ""]),
    ("fill_in_the_blank", dict(options=["go", "goes"], correct_answer="goes", question="She {blank} home."),
     ["goes"], ["go"]),
    ("dialogue_completion", dict(options=[], correct_answer="I'm fine, thanks.", question="A: How are you? B: {blank}"),
     ["I'm fine, thanks.", "im fine thanks"], ["I'm tired."]),
    ("dictation", dict(options=[], correct_answer="Nice to meet you."), ["nice to meet you", "Nice  to meet you."], ["Nice to see you"]),
    ("grammar_correction", dict(options=[], correct_answer="She goes to work.", question="Correct: 'She go to work.'"),
     ["She goes to work."], ["She go to work."]),
    ("arrange_the_sentence", dict(options=["every", "reads", "She", "morning"], correct_answer="She reads every morning."),
     ["She reads every morning"], ["She every reads morning"]),
    ("match_word_to_meaning", dict(options=["one", "two", "một", "hai"], correct_answer="one:một, two:hai"),
     ["one:một, two:hai", "two:hai, one:một"], ["one:hai, two:một", "one:một"]),
    ("categorization", dict(options=["apple", "pear", "dog", "fruit", "fruit", "animal"], correct_answer="apple:fruit, pear:fruit, dog:animal"),
     ["dog:animal, apple:fruit, pear:fruit"], ["apple:animal, pear:fruit, dog:animal"]),
    ("cognitive_fluidity", dict(options=["a", "b", "x", "y"], correct_answer="a:x, b:y"), ["b:y, a:x"], ["a:y, b:x"]),
    ("short_writing_answer", dict(options=[], correct_answer="I usually eat rice for lunch.", question="Write a sentence about lunch."),
     ["I usually have rice for lunch every day."], ["asdf qwer zxcv", "ok"]),
    ("speaking_repeat", dict(options=[], correct_answer="I listen to music."), ["I listen to music", "i listen to music."], ["Banana yellow"]),
    ("pronunciation_practice", dict(options=[], correct_answer="comfortable"), ["comfortable"], ["table"]),
]


@pytest.mark.parametrize("ui_type, fields, right, wrong", CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)])
def test_widget_payloads_are_graded_by_the_stored_exercise(ui_type, fields, right, wrong):
    exercise = {"id": "e1", "ui_type": ui_type, "question": "Q?", **fields}
    exercise.setdefault("type", base_type_for(ui_type))
    for sent in right:
        assert grade(exercise, sent), f"{ui_type}: {sent!r} should be right"
    for sent in wrong:
        assert not grade(exercise, sent), f"{ui_type}: {sent!r} should be wrong"


@pytest.mark.parametrize("ui_type, fields, right, wrong", CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)])
def test_a_wrong_question_type_from_the_client_changes_nothing(ui_type, fields, right, wrong):
    exercise = {"id": "e1", "ui_type": ui_type, "question": "Q?", **fields}
    for claimed in ("multiple_choice", "fill_blank", "matching", "true_false", None):
        assert grade(exercise, right[0], claimed), (ui_type, claimed)
        assert not grade(exercise, wrong[0], claimed), (ui_type, claimed)


def test_choices_that_share_a_prefix_before_a_comma_are_different_answers():
    first = "Why: Magic, fun, friends."
    other = "Why: Magic, boring, lonely."
    assert not _answers_match(other, first, "multiple_choice", "multiple_choice", "Q")
    assert _answers_match(first, first, "multiple_choice", "multiple_choice", "Q")


def test_choices_that_differ_only_in_capitals_are_different_answers():
    assert not _answers_match("pho-TO-gra-phy", "PHO-to-gra-phy", "multiple_choice", "multiple_choice", "Q")
    assert _answers_match("PHO-to-gra-phy", "PHO-to-gra-phy", "multiple_choice", "multiple_choice", "Q")


def test_a_typed_answer_reads_the_same_with_a_hyphen_as_a_space_or_closed_up():
    for typed in ("check-in", "check in", "checkin", "Check-In."):
        assert _answers_match(typed, "check-in", "fill_blank", "fill_in_the_blank", "We {blank} now")
    assert not _answers_match("check out", "check-in", "fill_blank", "fill_in_the_blank", "We {blank} now")


def test_accents_typed_in_either_unicode_form_match():
    composed = "bạn khỏe không"
    decomposed = "bạn khỏe không"
    assert composed != decomposed
    assert _answers_match(decomposed, composed, "translate", "translation_choice", "Q")


def test_only_matching_exercises_are_read_as_pairs():
    assert _normalize_answer("b:2, a:1", "matching") == "a:1, b:2"
    assert _normalize_answer("b:2, a:1", "multiple_choice") == "b:2, a:1"


@pytest.mark.parametrize("ui_type", ["speaking_repeat", "pronunciation_practice"])
def test_a_speaking_exercise_cannot_carry_options(ui_type):
    exercise = {
        "id": "e1", "ui_type": ui_type, "question": "Which is stressed?",
        "options": ["PHO-to-gra-phy", "pho-TO-gra-phy"], "correct_answer": "PHO-to-gra-phy",
    }
    assert any("use multiple_choice" in p for p in exercise_shape_problems(exercise))
