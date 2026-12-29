"""Whether a lesson answer matches the key, by question type."""

import logging
import re
import unicodedata
from typing import Optional

from app.core.free_form_writing import grade_free_form
from app.services.concept_ids import FREE_FORM_WRITING_UI_TYPES

logger = logging.getLogger(__name__)

# Types whose answer is typed or assembled text. The client sends "translation"
# (not "translate") and "reorder" builds its sentence from a word bank that has
# no punctuation, so all of them compare on words alone.
_FREE_TEXT_QUESTION_TYPES = {
    "fill_blank", "translate", "translation", "reorder", "listening", "speaking",
}


def _normalize_answer(answer: any, question_type: str) -> str:
    """Normalize answer for comparison"""
    if answer is None:
        return ""

    ans_str = unicodedata.normalize("NFC", str(answer)).strip().lower()

    if question_type in _FREE_TEXT_QUESTION_TYPES:
        import re
        return " ".join(re.sub(r'[^\w\s]', '', ans_str).split())

    # Pair types only: order of pairs is irrelevant. Never inferred from the
    # text, because a choice such as "Why: Magic, fun, friends." contains a ":"
    # and a "," too, and reading it as pairs dropped everything after the first
    # comma, so two different options graded as the same answer.
    if question_type == 'matching':
        try:
            pairs = []
            for part in ans_str.split(','):
                if ':' in part:
                    k, v = part.split(':', 1)
                    pairs.append((k.strip(), v.strip()))
            pairs.sort()
            return ', '.join(f"{k}:{v}" for k, v in pairs)
        except Exception:
            logger.debug("pair normalisation failed; grading the raw answer", exc_info=True)

    # Handle boolean types
    if question_type == 'true_false':
        if ans_str in ['true', 'yes', '1', 'đúng']:
            return 'true'
        elif ans_str in ['false', 'no', '0', 'sai']:
            return 'false'

    return ans_str


_CONTRACTIONS = [
    (re.compile(r"\bwon't\b"), "will not"), (re.compile(r"\bcan't\b|\bcannot\b"), "can not"),
    (re.compile(r"\bshan't\b"), "shall not"), (re.compile(r"(\w)n't\b"), r"\1 not"),
    (re.compile(r"\bi'm\b"), "i am"), (re.compile(r"(\w)'re\b"), r"\1 are"),
    (re.compile(r"(\w)'ve\b"), r"\1 have"), (re.compile(r"(\w)'ll\b"), r"\1 will"),
]


def _expand_contractions(text: str) -> str:
    """Spoken "I'm" and "I am" sound the same, so dictation takes either. 's and 'd stay: they are ambiguous."""
    text = text.replace("\u2019", "'")
    for pattern, full in _CONTRACTIONS:
        text = pattern.sub(full, text)
    return text


# Dictation is graded on what was heard; elsewhere a contraction can be the point of the question.
_HEARD_TYPES = {"dictation", "listen_and_choose"}


def _hyphen_forms(text: str) -> set[str]:
    """A typed answer reads the same with a hyphen as a space or closed up."""
    return {
        " ".join(re.sub(r"[-\u2010-\u2015]", " ", text).split()),
        re.sub(r"[-\u2010-\u2015]", "", text),
    }


# Exercises whose answer is the learner's own words. A model answer exists, but
# it is one acceptable phrasing out of many — "Cartels see soccer as a way to
# gain power." is a correct response to a prompt whose stored answer reads "The
# cartels want to use soccer to gain power", and no string comparison will ever
# agree. Dictation and translation are deliberately absent: those do have one
# right answer, so matching them exactly is correct.
_FREE_FORM_WRITING_UI_TYPES = FREE_FORM_WRITING_UI_TYPES


def _is_free_form_writing(ui_type: Optional[str]) -> bool:
    return str(ui_type or "").lower() in _FREE_FORM_WRITING_UI_TYPES


def _answers_match(
    user_answer: any,
    correct_answer: any,
    question_type: str,
    ui_type: Optional[str] = None,
    question: str = "",
) -> bool:
    if str(ui_type or "").lower() in {
        "speaking_repeat",
        "pronunciation_practice",
    }:
        return _speaking_answers_match(user_answer, correct_answer)

    if _is_free_form_writing(ui_type):
        # Never verbatim: a right answer has many phrasings. What is checkable
        # is that it is English, that a translation carries the model answer's
        # meaning and that a named word was used; see free_form_writing.
        return grade_free_form(str(user_answer or ""), str(correct_answer or ""), question)

    if question_type in _CHOICE_QUESTION_TYPES:
        # The learner picked one of the listed options, so the text is compared
        # as it is: options that differ only in capitals (stress marks, "US"/"us")
        # are different answers.
        return _exact_choice(user_answer) == _exact_choice(correct_answer)

    if question_type in _FREE_TEXT_QUESTION_TYPES:
        raw_user = unicodedata.normalize("NFC", str(user_answer or "")).lower()
        raw_correct = unicodedata.normalize("NFC", str(correct_answer or "")).lower()
        if str(ui_type or "").lower() in _HEARD_TYPES:
            raw_user, raw_correct = _expand_contractions(raw_user), _expand_contractions(raw_correct)
        return bool(
            {_normalize_answer(f, question_type) for f in _hyphen_forms(raw_user)}
            & {_normalize_answer(f, question_type) for f in _hyphen_forms(raw_correct)}
        )

    return _normalize_answer(user_answer, question_type) == _normalize_answer(
        correct_answer,
        question_type,
    )


_CHOICE_QUESTION_TYPES = {"multiple_choice"}


def _exact_choice(value: any) -> str:
    return " ".join(unicodedata.normalize("NFC", str(value or "")).split())


def _speaking_answers_match(
    user_answer: any,
    correct_answer: any,
    approval_threshold: float = 0.85,
) -> bool:
    user_normalized = _normalize_answer(user_answer, "translate")
    correct_normalized = _normalize_answer(correct_answer, "translate")
    if not user_normalized or not correct_normalized:
        return False

    similarity = _text_similarity(user_normalized, correct_normalized)
    return similarity >= approval_threshold


def _text_similarity(first: str, second: str) -> float:
    if first == second:
        return 1.0 if first else 0.0
    if not first or not second:
        return 0.0

    previous = list(range(len(second) + 1))
    for first_index, first_character in enumerate(first):
        current = [first_index + 1]
        for second_index, second_character in enumerate(second):
            substitution_cost = 0 if first_character == second_character else 1
            current.append(
                min(
                    current[second_index] + 1,
                    previous[second_index + 1] + 1,
                    previous[second_index] + substitution_cost,
                )
            )
        previous = current

    longest_length = max(len(first), len(second))
    return (longest_length - previous[-1]) / longest_length


def stars_for_score(score: float) -> int:
    """Stars awarded for a lesson score."""
    if score >= 90:
        return 3
    if score >= 80:
        return 2
    if score >= 70:
        return 1
    return 0
