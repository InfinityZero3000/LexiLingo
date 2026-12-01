"""What one lesson hint reveals, per exercise shape.

A hint is bought from the attempt's pool (3 free + Hint Pack bonus) and costs
3 XP on that question. It must help without answering: a choice question
keeps at least two options, a typed answer shows only its first letter.
Pure functions over one exercise dict from ``Lesson.content``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from app.models.course import _PAIR_UI_TYPES, arrange_tiles

FREE_HINTS_PER_ATTEMPT = 3

# Nothing to reveal without giving it away, or no single right answer.
_NO_HINT_UI_TYPES = {
    "true_or_false",
    "short_writing_answer",
    "speaking_repeat",
    "pronunciation_practice",
    "vocabulary_flashcard",
}


@dataclass(frozen=True, slots=True)
class LessonHint:
    kind: str  # "eliminate" | "text"
    eliminated: list[str] = field(default_factory=list)
    text: str | None = None


def hints_remaining(bonus_hints: int, hints_used: int) -> int:
    return max(0, FREE_HINTS_PER_ATTEMPT + (bonus_hints or 0) - (hints_used or 0))


def _mask(word: str) -> str:
    return " ".join([word[0]] + ["_" if ch.isalnum() else ch for ch in word[1:]])


def build_hint(exercise: dict[str, Any]) -> LessonHint | None:
    """The hint for this exercise, or None when it has none to give."""
    ui_type = exercise.get("ui_type") or exercise.get("type")
    answer = str(exercise.get("correct_answer") or "").strip()
    if ui_type in _NO_HINT_UI_TYPES or not answer:
        return None

    if ui_type in _PAIR_UI_TYPES:
        first_pair = answer.split(",")[0].strip()
        if ":" not in first_pair:
            return None
        key, value = (part.strip() for part in first_pair.split(":", 1))
        return LessonHint(kind="text", text=f"{key} → {value}")

    if ui_type == "arrange_the_sentence":
        tiles = arrange_tiles(answer)
        return LessonHint(kind="text", text=f"{tiles[0]} …") if len(tiles) > 1 else None

    options = [o for o in exercise.get("options") or [] if isinstance(o, str)]
    if answer in options:
        # A choice question only ever strikes options; with two left there is
        # nothing to strike without handing over the answer.
        if len(options) < 3:
            return None
        wrong = [o for o in options if o != answer]
        # Seeded by question id, so asking again shows the same two.
        random.Random(str(exercise.get("id"))).shuffle(wrong)
        return LessonHint(kind="eliminate", eliminated=wrong[: min(2, len(options) - 2)])

    first_word = answer.split()[0]
    # A one-letter word's first letter is the whole answer.
    return LessonHint(kind="text", text=_mask(first_word)) if len(first_word) > 1 else None


def hint_kind(exercise: dict[str, Any]) -> str | None:
    hint = build_hint(exercise)
    return hint.kind if hint else None
