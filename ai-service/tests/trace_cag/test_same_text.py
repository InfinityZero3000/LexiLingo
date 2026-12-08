"""A diagnosis whose "correction" equals the learner's own span is not an error."""
import pytest

from api.services.trace_cag.nodes_v2 import _same_text, is_pedagogical_error


@pytest.mark.parametrize("a,b", [
    ("was eaten by me", "was eaten by me"),
    ("Was eaten by me", "was eaten by me."),
    ('"was eaten by me"', "was  eaten by me"),
    ("food, it", "food; it"),
])
def test_same_text_true(a, b):
    assert _same_text(a, b)


@pytest.mark.parametrize("a,b", [
    ("I has", "I have"),
    ("was eaten by me", "was eaten"),
    ("go", ""),
])
def test_same_text_false(a, b):
    assert not _same_text(a, b)


@pytest.mark.parametrize("span,correction,err_type", [
    ("food, it", "food; it", "punctuation"),
    ("food, it", "food; it", "other"),
    ("food, it", "food, and it", "punctuation"),
    ("hello", "Hello", "capitalization"),
    ("", "something", "grammar"),
])
def test_is_pedagogical_error_rejects_punctuation_and_noop(span, correction, err_type):
    assert not is_pedagogical_error(span, correction, err_type)


@pytest.mark.parametrize("span,correction,err_type", [
    ("I goes", "I go", "subject_verb_agreement"),
    ("a apple", "an apple", "article_a_an"),
    ("food, it", "food, and it", "conjunction"),
])
def test_is_pedagogical_error_keeps_real_mistakes(span, correction, err_type):
    assert is_pedagogical_error(span, correction, err_type)
