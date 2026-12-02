"""Each exercise must reach a widget that can show it (app/services/template_fit.py)."""
from app.models.course import repaired_shape_problems
from app.services.template_fit import has_quoted_sentence, retyped


def _ex(ui_type, question, options=None, answer="", **extra):
    return {"id": "e1", "ui_type": ui_type, "type": "translate", "question": question,
            "options": options, "correct_answer": answer, **extra}


def test_a_speaking_item_with_options_becomes_the_choice_question_it_is():
    # The speaking widget shows only the answer: question and options never appeared.
    fixed, reason = retyped(_ex("speaking_repeat", "Which response extends the answer best?",
                                ["Yes.", "Yes, because I love it.", "No."], "Yes, because I love it."))
    assert fixed["ui_type"] == "multiple_choice" and fixed["type"] == "multiple_choice"
    assert repaired_shape_problems(fixed) == [] and "choice question" in reason


def test_a_true_false_speaking_item_becomes_true_or_false():
    fixed, _ = retyped(_ex("pronunciation_practice", "True or False: 'an apple' links the n.",
                           ["true", "false"], "true"))
    assert (fixed["ui_type"], fixed["options"], fixed["correct_answer"]) == ("true_or_false", ["True", "False"], "True")


def test_a_correction_without_a_sentence_becomes_a_gap_fill():
    fixed, _ = retyped(_ex("grammar_correction", "We {blank} to school by bus every morning.", None, "go"))
    assert fixed["ui_type"] == "fill_in_the_blank" and fixed["type"] == "fill_blank"


def test_items_that_fit_their_widget_are_left_alone():
    assert retyped(_ex("speaking_repeat", "Repeat: 'I listen to music.'", None, "I listen to music.")) is None
    assert retyped(_ex("grammar_correction", "Correct the sentence: 'She go to work.'", None, "She goes to work.")) is None


def test_apostrophes_are_not_quotes():
    assert not has_quoted_sentence("Review this model essay's introduction and didn't say")
    assert has_quoted_sentence("Correct this: 'You didn't send the report.'")
