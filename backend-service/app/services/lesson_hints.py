"""What one lesson hint reveals, per exercise shape.

A hint is bought from the attempt's pool (3 free + Hint Pack bonus) and costs
3 XP on that question. It must help without answering: a choice question
keeps at least two options, a typed answer shows only its first letter.
Pure functions over one exercise dict from ``Lesson.content``.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

from app.models.course import _PAIR_UI_TYPES, arrange_tiles

FREE_HINTS_PER_ATTEMPT = 3
MAX_HINTS_PER_QUESTION = 1


@dataclass(frozen=True, slots=True)
class LessonHint:
    kind: str  # "eliminate" | "text"
    eliminated: list[str] = field(default_factory=list)
    text: str | None = None


def hints_remaining(bonus_hints: int, hints_used: int) -> int:
    return max(0, FREE_HINTS_PER_ATTEMPT + (bonus_hints or 0) - (hints_used or 0))


def _mask(word: str) -> str:
    return " ".join([word[0]] + ["_" if ch.isalnum() else ch for ch in word[1:]])


def _masked_explanation_clue(exercise: dict[str, Any], answer: str) -> str | None:
    explanation = str(exercise.get("explanation") or "").strip()
    if not explanation:
        return None
    first_sentence = re.split(r"(?<=[.!?])\s+", explanation, maxsplit=1)[0].strip()
    clue = first_sentence[:140]
    if answer:
        clue = re.sub(
            rf"\b{re.escape(answer)}\b",
            "___",
            clue,
            flags=re.IGNORECASE,
        )
    return clue or None


def build_hint(exercise: dict[str, Any]) -> LessonHint:
    """The hint for this exercise: admin exact hint first, then auto-generated fallback."""
    custom_hint = str(exercise.get("hint") or "").strip()
    if custom_hint:
        return LessonHint(kind="text", text=custom_hint)

    ui_type = exercise.get("ui_type") or exercise.get("type")
    answer = str(exercise.get("correct_answer") or "").strip()

    if ui_type in _PAIR_UI_TYPES and answer:
        first_pair = answer.split(",")[0].strip()
        if ":" in first_pair:
            key, value = (part.strip() for part in first_pair.split(":", 1))
            return LessonHint(kind="text", text=f"{key} → {value}")

    if ui_type == "arrange_the_sentence" and answer:
        tiles = arrange_tiles(answer)
        if len(tiles) > 1:
            return LessonHint(kind="text", text=f"{tiles[0]} …")

    options = [o for o in exercise.get("options") or [] if isinstance(o, str)]
    if answer and answer in options:
        # A choice question only strikes options when at least 3 options exist,
        # so 2-option questions fall back to a non-spoiling text clue.
        if len(options) >= 3:
            wrong = [o for o in options if o != answer]
            # Seeded by question id, so asking again shows the same two.
            random.Random(str(exercise.get("id"))).shuffle(wrong)
            return LessonHint(
                kind="eliminate",
                eliminated=wrong[: min(2, len(options) - 2)],
            )
        clue = _masked_explanation_clue(exercise, answer)
        return LessonHint(
            kind="text",
            text=clue or "Check the key words and grammar rule carefully.",
        )

    if answer:
        words = answer.split()
        first_word = words[0]
        if len(first_word) > 1:
            return LessonHint(kind="text", text=_mask(first_word))
        if len(words) > 1:
            return LessonHint(kind="text", text=f"{first_word} …")

    for meta_key in ("phonetic", "ipa", "meaning"):
        meta = str(exercise.get(meta_key) or "").strip()
        if meta:
            return LessonHint(kind="text", text=meta)

    clue = _masked_explanation_clue(exercise, answer)
    return LessonHint(
        kind="text",
        text=clue or "Read the prompt and context carefully.",
    )


def hint_kind(exercise: dict[str, Any]) -> str:
    return build_hint(exercise).kind
