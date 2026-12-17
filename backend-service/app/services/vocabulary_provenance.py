"""Reviewed catalog labels: CEFR matching never grants definition provenance."""
from __future__ import annotations

import csv
from pathlib import Path

from app.models.vocabulary import BASIC_DISCOVERY_WORDS, normalized_vocabulary_word
from app.services.vocabulary_catalog_policy import has_tag, is_placeholder_definition

POS_ALIASES = {
    "n": "noun", "number": "noun", "v": "verb", "be-verb": "verb", "do-verb": "verb",
    "have-verb": "verb", "adj": "adjective", "determiner": "adjective", "adv": "adverb",
}


def load_cefr_labels(cefr_j: Path, octanove: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """Match exact normalized headword and POS; prefer CEFR-J on overlap."""
    result = {}
    for path, source in ((cefr_j, "cefr_j"), (octanove, "octanove")):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                pos = row["pos"].strip().lower()
                pos = POS_ALIASES.get(pos, pos)
                level = row["CEFR"].strip().upper().rstrip("+")
                if level not in {"A1", "A2", "B1", "B2", "C1", "C2"}:
                    continue
                for variant in row["headword"].split("/"):
                    key = (normalized_vocabulary_word(variant), pos)
                    result.setdefault(key, (level, source))
    return result


def provenance_values(item, labels: dict) -> dict:
    normalized = normalized_vocabulary_word(item.word)
    values = {"normalized_word": normalized, "is_basic": normalized in BASIC_DISCOVERY_WORDS}
    pos = getattr(item.part_of_speech, "value", item.part_of_speech)
    label = labels.get((normalized, pos))
    trusted_source = has_tag(item.tags, "anki_5000")
    # Manually reviewed metadata stays authoritative across idempotent reruns.
    if item.cefr_source == "manual" and item.content_status == "trusted":
        return values
    if trusted_source and not is_placeholder_definition(item.definition) and label:
        values.update(difficulty_level=label[0], cefr_source=label[1], content_status="trusted")
    elif trusted_source:
        values.update(cefr_source="frequency", content_status="unverified")
    return values
