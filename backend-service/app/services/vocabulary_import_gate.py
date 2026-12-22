"""The one rule every bulk vocabulary import applies: a card goes in complete or not at all.

Complete = headword, part of speech, CEFR level, IPA, a real English definition, an example
and, for each of vi/es/fr/ja/ko/zh, a short gloss and the translated definition. A row with
anything missing is reported back to the caller, never written half-filled: half-filled
rows were how 2,906 mislabelled duplicate cards and 264 untranslated ones reached learners.
"""

from __future__ import annotations

from app.crud.vocabulary import vocabulary_crud
from app.models.vocabulary import DifficultyLevel, PartOfSpeech
from app.services.vocabulary_translation import merge_result, missing_parts, real_definition

POS_VALUES = {p.value for p in PartOfSpeech}
LEVEL_VALUES = {d.value for d in DifficultyLevel}


def known(row: dict) -> dict:
    """The row's translations in the shape merge_result reads."""
    return {
        "gloss": row,
        "definition_translation": row.get("definitions") or {},
        "example": (row.get("examples") or [""])[0],
    }


def import_gaps(row: dict) -> list[str]:
    """What the row still lacks: ``word``, ``pos``, ``level``, ``pronunciation``,
    ``definition``, ``example``, ``gloss.<loc>`` or ``definition.<loc>``. Empty = importable.

    ``row`` holds word, pos, level, definition, pronunciation, the six glosses under their
    locale keys, ``definitions`` {locale: text} and ``examples`` [text].
    """
    word = row.get("word") or ""
    definition = real_definition(row.get("definition"))
    gaps = []
    if not word or len(word) > 255 or vocabulary_crud.normalize_word(word) != word:
        gaps.append("word")
    if row.get("pos") not in POS_VALUES:
        gaps.append("pos")
    if row.get("level") not in LEVEL_VALUES:
        gaps.append("level")
    if not 0 < len((row.get("pronunciation") or "").strip()) <= 100:
        gaps.append("pronunciation")
    if (
        definition.strip().casefold() == word.casefold()
        or not vocabulary_crud.has_reviewable_definition(definition)
    ):
        return gaps + ["definition"]
    _, tr = merge_result(definition, {}, known(row), False, word)
    return gaps + missing_parts(definition, tr, word)


def translation_of(row: dict) -> dict:
    """The DB ``translation`` value of a complete row."""
    _, tr = merge_result(real_definition(row.get("definition")), {}, known(row), False, row["word"])
    return tr
