"""One concept-id namespace for learner state.

Chat diagnosis and the knowledge graph name concepts ``concept:grammar.x`` /
``concept:vocab.word.x``; lessons, vocabulary review and games write
``grammar:x`` / ``vocab:x``. Stored rows use the short form, so a weakness
seen in chat and the same weakness seen in a lesson land on one row.
"""

from __future__ import annotations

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
