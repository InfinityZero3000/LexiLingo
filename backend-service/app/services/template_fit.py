"""Exercises whose ui_type sends them to a widget that cannot show them, and the type that can."""

from __future__ import annotations

import copy
import re
from typing import Any

from app.models.course import base_type_for, option_text, repaired_shape_problems

# A quote that is not an apostrophe inside a word ("didn't", "essay's").
_QUOTED = re.compile(
    r"(?<![A-Za-z])'((?:[^']|(?<=[A-Za-z])'(?=[A-Za-z])){3,}?)'(?![A-Za-z])"
    r'|"([^"]{3,})"|[\u2018\u201c]([^\u2019\u201d]{3,})[\u2019\u201d]'
)
_SPEAKING = {"speaking_repeat", "pronunciation_practice"}


def has_quoted_sentence(question: str) -> bool:
    return bool(_QUOTED.search(question))


def retyped(exercise: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
    """The exercise under the ui_type its content needs, with the reason; None if it fits."""
    ui_type = exercise.get("ui_type")
    question = str(exercise.get("question") or "")
    answer = str(exercise.get("correct_answer") or "").strip()
    options = [option_text(o).strip() for o in exercise.get("options") or []]
    fixed = copy.deepcopy(exercise)

    if ui_type in _SPEAKING and len(options) >= 2 and answer in options:
        # The speaking widget shows only the answer and asks to read it aloud, so the
        # question and the other options were never on screen.
        if {o.lower() for o in options} == {"true", "false"}:
            fixed.update(ui_type="true_or_false", options=["True", "False"], correct_answer=answer.capitalize())
        else:
            fixed["ui_type"] = "multiple_choice"
        reason = f"{ui_type} with {len(options)} options is a choice question"
    elif ui_type == "grammar_correction" and "{blank}" in question and not has_quoted_sentence(question):
        # The correction widget prints the question as "Incorrect sentence: …"; a gap is not one.
        fixed["ui_type"] = "fill_in_the_blank"
        reason = "grammar_correction with a {blank} and no sentence to correct is a gap fill"
    else:
        return None
    fixed["type"] = base_type_for(fixed["ui_type"])
    if repaired_shape_problems(fixed):
        return None
    return fixed, reason
