"""CEFR word list used to measure how a course's vocabulary spreads over levels.

The list is CEFR-J (commercial licence): it is read here and only aggregates leave
this module. `level_distribution` returns counts per level, never a word -> level pair.
"""
from __future__ import annotations

import functools
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

LEVELS: tuple[str, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")
_RANK = {level: index for index, level in enumerate(LEVELS)}
_VOWELS = "aeiou"

LEXICON_PATH = Path(__file__).resolve().parents[2] / "data" / "lexicon" / "cefr_vocabulary.jsonl"


def _keep_lowest(lexicon: dict[str, str], spelling: object, level: str) -> None:
    word = str(spelling or "").strip().lower()
    if not word or not word.isalpha():
        return
    current = lexicon.get(word)
    if current is None or _RANK[level] < _RANK[current]:
        lexicon[word] = level


@functools.lru_cache(maxsize=1)
def _lexicon() -> Mapping[str, str]:
    lexicon: dict[str, str] = {}
    if not LEXICON_PATH.exists():
        return lexicon
    with open(LEXICON_PATH, encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            level = str(row.get("cefr") or "").upper()
            if level not in _RANK:
                continue
            for spelling in {row.get("word"), *(row.get("variants") or [])}:
                _keep_lowest(lexicon, spelling, level)
    return lexicon


def lexicon_available() -> bool:
    return bool(_lexicon())


def _candidates(word: str) -> Iterable[str]:
    """Plausible base forms, most specific first (the backend's measure, kept identical)."""
    yield word
    for suffix, replacements in (
        ("ies", ("y",)),
        ("ied", ("y",)),
        ("ier", ("y",)),
        ("iest", ("y",)),
        ("es", ("", "e")),
        ("s", ("",)),
        ("ing", ("", "e")),
        ("ed", ("", "e")),
        ("ly", ("", "le")),
        ("er", ("", "e")),
        ("est", ("", "e")),
    ):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            stem = word[: -len(suffix)]
            for replacement in replacements:
                yield stem + replacement
            if (
                suffix in ("ing", "ed", "er", "est")
                and len(stem) >= 4
                and stem[-1] == stem[-2]
                and stem[-1] not in _VOWELS
            ):
                yield stem[:-1]


def lookup(word: str) -> str | None:
    lexicon = _lexicon()
    for candidate in _candidates(word):
        level = lexicon.get(candidate)
        if level:
            return level
    return None


def level_distribution(words: Mapping[str, int]) -> dict[str, object]:
    """Occurrences per CEFR level and how many fell outside the list."""
    counts = {level: 0 for level in LEVELS}
    unlisted = 0
    for word, occurrences in words.items():
        level = lookup(str(word).lower())
        if level in counts:
            counts[level] += occurrences
        else:
            unlisted += occurrences
    return {"counts": counts, "unlisted": unlisted}
