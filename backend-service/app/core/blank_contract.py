"""One rule for every gap in a question: the answer must fit the blank it fills.

The learner sees a blank and a text box. Anything that makes the two disagree
shipped once as an unanswerable question: a gap written as `___` that the typed
widget does not draw, two gaps for one answer, an answer that repeats the
sentence around the gap, a gap whose width implied a different word length.
Pure functions, so the admin forms, the generators and the repair script all
apply the same rule and say the same thing.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

BLANK = "{blank}"

GAP_UI_TYPES = frozenset({"fill_in_the_blank", "dialogue_completion"})

_RAW_GAP = re.compile(r"_{2,}")
_WORD = re.compile(r"[\w']+", re.UNICODE)
_CLOSING_PUNCTUATION = ".?!,;:"
_TRAILING_PUNCTUATION = re.compile(r"[.?!]+$")


def count_gaps(text: str) -> int:
    return text.count(BLANK) + len(_RAW_GAP.findall(text))


def normalize_gap_markers(text: str) -> str:
    """`___` becomes `{blank}`; the typed widget only draws a gap for `{blank}`."""
    return _RAW_GAP.sub(BLANK, text)


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text)]


def _contains_run(words: list[str], run: list[str]) -> bool:
    n = len(run)
    return n > 0 and any(words[i : i + n] == run for i in range(len(words) - n + 1))


def blank_problems(ui_type: str, question: str, answer: str, options: list[str]) -> list[str]:
    """Why `answer` cannot fill the gap in `question`; [] when it can.

    `options` are the choices already reduced to text. Choice types may keep a
    `___` gap (the choice widget draws it), but never more than one.
    """
    problems: list[str] = []
    gaps = count_gaps(question)
    is_gap_type = ui_type in GAP_UI_TYPES
    picks_from_options = len([o for o in options if o]) >= 2

    if _RAW_GAP.search(answer):
        problems.append("correct_answer holds underscores: it must be the word(s) that fill the gap")
    # With options to pick from, one option can fill every gap ("rains / will stay");
    # a typed answer has one box for however many gaps there are.
    if gaps > 1 and ui_type != "short_writing_answer" and not picks_from_options:
        problems.append(
            f"question has {gaps} gaps but one correct_answer: split it into one exercise per gap"
        )
    if not is_gap_type:
        return problems

    if gaps == 0:
        if ui_type == "fill_in_the_blank" and not picks_from_options:
            problems.append("needs a {blank} in the question, or options to choose from")
        return problems
    if _RAW_GAP.search(question):
        problems.append(
            "the gap is written as underscores: write {blank}, the only gap the answer box is drawn for"
        )
    if gaps != 1 or not answer or BLANK in answer:
        return problems

    # The sentence around the one gap (raw underscores count the same as {blank}).
    marker = re.compile(re.escape(BLANK) + "|" + _RAW_GAP.pattern)
    before, after = marker.split(question, maxsplit=1)
    answer_words = _words(answer)
    if not picks_from_options:
        if _contains_run(answer_words, _words(after)[:2]) and len(_words(after)) >= 2:
            problems.append("correct_answer repeats the words that come after the gap")
        if _contains_run(answer_words, _words(before)[-2:]) and len(_words(before)) >= 2:
            problems.append("correct_answer repeats the words that come before the gap")
        if _TRAILING_PUNCTUATION.search(answer) and after.lstrip()[:1] in tuple(_CLOSING_PUNCTUATION):
            problems.append("correct_answer ends in punctuation that the sentence already has after the gap")
    return problems


def choice_answer_text(answer: Any, options: list[Any]) -> str | None:
    """The option a question-bank `answer` points at, or None when it is not exactly one."""
    from app.services.level_exam_service import correct_option

    return correct_option(SimpleNamespace(answer=answer, options=options))


def question_bank_problems(
    prompt: str, question_type: str | None, options: list[Any] | None, answer: Any
) -> list[str]:
    """The same rule for a `question_bank` row (admin create/update)."""
    problems: list[str] = []
    gaps = count_gaps(prompt or "")
    kind = (question_type or "mcq").lower()
    option_list = [o for o in (options or []) if isinstance(o, (str, int, float))]
    if gaps > 1 and len(option_list) < 2:
        problems.append(
            f"prompt has {gaps} gaps but one answer: split it into one question per gap"
        )
    if kind in {"mcq", "multiple_choice", "single_choice"}:
        if len(option_list) >= 2 and choice_answer_text(answer, option_list) is None:
            problems.append("answer must be exactly one of the options")
    return problems
