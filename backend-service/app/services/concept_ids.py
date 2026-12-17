"""One concept-id namespace for learner state.

Chat diagnosis and the knowledge graph name concepts ``concept:grammar.x`` /
``concept:vocab.word.x``; lessons, vocabulary review and games write
``grammar:x`` / ``vocab:x``. Stored rows use the short form, so a weakness
seen in chat and the same weakness seen in a lesson land on one row.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

_KG_PREFIXES: tuple[tuple[str, str], ...] = (
    ("concept:vocab.word.", "vocab:"),
    ("concept:grammar.", "grammar:"),
    ("concept:error.", "error:"),
)


def canonical_concept_id(raw: str) -> str:
    concept_id = raw.strip()
    for prefix, short in _KG_PREFIXES:
        if concept_id.startswith(prefix):
            rest = concept_id[len(prefix):]
            return f"{short}{rest}" if rest else concept_id
    return concept_id


def is_canonical(concept_id: str) -> bool:
    return canonical_concept_id(concept_id) == concept_id


FREE_FORM_WRITING_UI_TYPES = frozenset({"short_writing_answer"})

COVERAGE_KEYS = ("lessons", "exercises", "free_form", "with_concept_id", "canonical")


def concept_coverage(lesson_contents: Iterable[Any]) -> dict[str, Any]:
    """How many gradable exercises can become concept evidence.

    Free-form writing never does (its id is withheld at grading), so it is
    counted apart and left out of both sides of the ratio. Format check only:
    membership in the knowledge graph is not looked at.
    """
    counts = dict.fromkeys(COVERAGE_KEYS, 0)
    for content in lesson_contents:
        counts["lessons"] += 1
        exercises = content.get("exercises") if isinstance(content, dict) else None
        for exercise in exercises if isinstance(exercises, list) else []:
            if not isinstance(exercise, dict):
                continue
            counts["exercises"] += 1
            if str(exercise.get("ui_type") or "").lower() in FREE_FORM_WRITING_UI_TYPES:
                counts["free_form"] += 1
                continue
            concept_id = exercise.get("concept_id")
            if isinstance(concept_id, str) and concept_id.strip():
                counts["with_concept_id"] += 1
                counts["canonical"] += is_canonical(concept_id)
    gradable = counts["exercises"] - counts["free_form"]
    counts["coverage_pct"] = round(100 * counts["with_concept_id"] / gradable, 1) if gradable else None
    return counts
