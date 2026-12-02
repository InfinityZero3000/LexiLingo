"""Learner-facing order of a choice exercise's options."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Sequence
from typing import Any

# Generated content puts the right answer first or second (84% of 417 published
# choice items on 2026-12-02) and nothing reordered it, so tapping the top two
# answers won. Pair types and word banks are shuffled by their own widgets, and
# True/False keeps its fixed order.
SHUFFLED_UI_TYPES = frozenset({
    "multiple_choice", "listen_and_choose", "translation_choice", "collocation_choice",
    "reading_comprehension", "vocabulary_flashcard", "image_based_choice",
    "dialogue_completion", "fill_in_the_blank", "grammar_correction",
})


def learner_option_order(exercise_id: str, ui_type: str | None, options: Sequence[Any]) -> list[Any]:
    """The same exercise always shows the same order, so a retry looks unchanged."""
    ordered = list(options)
    if ui_type not in SHUFFLED_UI_TYPES or len(ordered) < 2:
        return ordered
    seed = int.from_bytes(hashlib.sha256(str(exercise_id).encode()).digest()[:8], "big")
    random.Random(seed).shuffle(ordered)
    return ordered
