"""Reviewed catalog labels: CEFR matching never grants definition provenance."""
from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy import inspect

from app.models.vocabulary import BASIC_DISCOVERY_WORDS, VocabularyItem, normalized_vocabulary_word
from app.services.vocabulary_catalog_policy import is_placeholder_definition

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


def invalidate_edited_provenance(item: VocabularyItem) -> None:
    """An edited entry needs manual review even if its original Anki tags remain."""
    attrs = inspect(item).attrs
    if any(attrs[key].history.has_changes() for key in ("word", "part_of_speech", "definition", "difficulty_level")):
        item.cefr_source = "manual"
        if item.content_status != "user":
            item.content_status = "unverified"
        elif attrs["definition"].history.has_changes():
            # A learner's word becomes public only once their text is replaced,
            # translation included.
            item.content_status = "unverified"
            if not attrs["translation"].history.has_changes():
                item.translation = None


def provenance_values(item: VocabularyItem, labels: dict) -> dict:
    normalized = normalized_vocabulary_word(item.word)
    values = {"normalized_word": normalized, "is_basic": normalized in BASIC_DISCOVERY_WORDS}
    # Preserve both approved and pending manual reviews across backfills.
    if item.cefr_source == "manual" or item.content_status == "user":
        return values
    pos = getattr(item.part_of_speech, "value", item.part_of_speech)
    label = labels.get((normalized, pos))
    # A topic or flattened tag cannot prove where a definition came from.
    trusted_source = isinstance(item.tags, dict) and item.tags.get("source") == "anki_5000"
    if not trusted_source:
        values.update(cefr_source="unverified", content_status="unverified")
    elif label and not is_placeholder_definition(item.definition):
        values.update(difficulty_level=label[0], cefr_source=label[1], content_status="trusted")
    else:
        values.update(cefr_source="frequency", content_status="unverified")
    return values
