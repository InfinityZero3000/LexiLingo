"""Learner-facing order of a choice exercise's options."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Sequence
from typing import Any

# Generated content puts the right answer first or second (84% of 417 published
# choice items on 2026-12-02) and nothing reordered it, so tapping the top two
# answers won. True/False keeps its fixed order.
SHUFFLED_UI_TYPES = frozenset({
    "multiple_choice", "listen_and_choose", "translation_choice", "collocation_choice",
    "reading_comprehension", "vocabulary_flashcard", "image_based_choice",
    "dialogue_completion", "fill_in_the_blank", "grammar_correction",
})
# Stored keys-then-values in answer order, so options[i] pairs with options[n+i].
# The widgets shuffle the right column on screen, but the API response is what
# DevTools shows: each half is shuffled here, separately, so pairs stay halves.
PAIR_UI_TYPES = frozenset({"match_word_to_meaning", "categorization", "cognitive_fluidity"})
# A word bank may be stored in sentence order: joined, it was the answer.
WORD_BANK_UI_TYPES = frozenset({"arrange_the_sentence"})


def learner_option_order(exercise_id: str, ui_type: str | None, options: Sequence[Any]) -> list[Any]:
    """The same exercise always shows the same order, so a retry looks unchanged."""
    ordered = list(options)
    if len(ordered) < 2:
        return ordered
    seed = int.from_bytes(hashlib.sha256(str(exercise_id).encode()).digest()[:8], "big")
    rng = random.Random(seed)
    if ui_type in PAIR_UI_TYPES and len(ordered) % 2 == 0:
        half = len(ordered) // 2
        key_order, value_order = list(range(half)), list(range(half))
        rng.shuffle(key_order)
        rng.shuffle(value_order)
        # The same permutation on both halves keeps every pair lined up (1 in 2 with two pairs).
        if key_order == value_order:
            value_order = value_order[1:] + value_order[:1]
        return [ordered[i] for i in key_order] + [ordered[half + i] for i in value_order]
    if ui_type in WORD_BANK_UI_TYPES and len(set(map(str, ordered))) > 1:
        shuffled = ordered[:]
        rng.shuffle(shuffled)
        if shuffled == ordered:
            shuffled = shuffled[1:] + shuffled[:1]
        return shuffled
    if ui_type in SHUFFLED_UI_TYPES:
        rng.shuffle(ordered)
    return ordered
