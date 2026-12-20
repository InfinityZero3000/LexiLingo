import asyncio
from unittest.mock import patch

import pytest

from api.services import lesson_grader, writing_features
from api.services.lesson_grader import LessonGradeRequest

_KNOWN = {"school", "student", "learn", "teacher", "book", "read", "good", "important", "idea"}
_PROSE = "the students learn at school and the teacher says that a good book is an important idea " * 2


def _lookup(word: str) -> str | None:
    return "B1" if word in _KNOWN else None


@pytest.fixture
def lexicon():
    with (
        patch.object(writing_features, "lookup", _lookup),
        patch.object(writing_features, "lexicon_available", return_value=True),
    ):
        yield


def test_prose_is_english_and_vowelless_text_is_not(lexicon) -> None:
    assert writing_features.looks_like_english(_PROSE)
    gibberish = "th stdnts lrn t schl nd th tchr sys tht gd bk s n mprtnt d " * 2
    assert not writing_features.looks_like_english(gibberish)


def test_short_text_and_missing_lexicon_never_block() -> None:
    assert writing_features.looks_like_english("xq zv")
    with patch.object(writing_features, "lexicon_available", return_value=False):
        assert writing_features.looks_like_english("xq zv wk jt hp bn tl mm pp")
        assert writing_features.english_share("anything") is None
        assert writing_features.extract("word " * 40) is None


def test_extract_needs_enough_words_and_has_one_value_per_feature(lexicon) -> None:
    assert writing_features.extract("too short") is None
    values = writing_features.extract(_PROSE)
    assert values is not None and len(values) == len(writing_features.FEATURE_NAMES)


def test_predict_is_clipped_and_needs_a_model(lexicon) -> None:
    n = len(writing_features.FEATURE_NAMES)
    model = {
        "features": list(writing_features.FEATURE_NAMES),
        "means": [0.0] * n,
        "scales": [1.0] * n,
        "targets": {"vocabulary": {"intercept": 99.0, "coefficients": [0.0] * n}},
    }
    with patch.object(writing_features, "load_model", return_value=model):
        assert writing_features.predict(_PROSE) == 5.0
        assert writing_features.predict(_PROSE, "missing") is None
    with patch.object(writing_features, "load_model", return_value=None):
        assert writing_features.predict(_PROSE) is None


def test_shipped_model_matches_the_feature_list() -> None:
    model = writing_features.load_model()
    assert model is not None
    assert {"vocabulary", "overall"} <= set(model["targets"])


def test_grader_abstains_on_non_english_without_calling_the_model(lexicon) -> None:
    answer = "th stdnts lrn t schl nd th tchr sys tht gd bk s n mprtnt d " * 2
    body = LessonGradeRequest(
        skill="writing", item_id="x", item_revision=1, cefr="B1",
        prompt="Write about school.", reference_variants=[], answer_text=answer,
    )
    with patch.object(lesson_grader, "request_groq_grade", autospec=True) as request:
        result = asyncio.run(lesson_grader.grade_lesson(body))
    request.assert_not_awaited()
    assert result.abstain and result.abstain_reason == "not_english"
