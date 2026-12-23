"""Offline headword inventory. Run from the checkout, outside the backend image.

Retain ai-service/data/ATTRIBUTION.md when distributing results. The CEFR JSONL
is the normalized version of the two vocabulary CSV files. Course exercises,
topic keywords and sentence corpora are not headword records.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

LOCALES = ("vi", "es", "fr", "ja", "ko", "zh")
POS = {
    "noun",
    "verb",
    "adjective",
    "adverb",
    "pronoun",
    "preposition",
    "conjunction",
    "interjection",
    "phrase",
}
ALIASES = {
    "adj": "adjective",
    "adv": "adverb",
    "prep": "preposition",
    "pron": "pronoun",
    "conj": "conjunction",
    "intj": "interjection",
}
# Dictionary dumps whose first gloss is often a rare, archaic or offensive sense (cafe =
# "convenience store", gook): they fill gaps in reviewed cards, never create one on their own.
REFERENCE_SOURCES = {"kaikki_reference", "wiktionary_reference"}
EXCLUSIONS = "scripts/vocabulary_exclusions.json"


def load_exclusions(path: Path) -> dict[tuple[str, str | None], str]:
    """Reviewed (word, part of speech or None for every part) -> why it must not become a card."""
    if not path.exists():
        return {}
    return {
        (" ".join(e["word"].lower().split()), e.get("pos")): e["reason"]
        for e in json.loads(path.read_text(encoding="utf-8"))
    }


def add_exclusions(path: Path, entries: list[dict]) -> int:
    """Append reviewed rejections, keeping the file sorted and free of repeats."""
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    seen = {(e["word"], e.get("pos")) for e in current}
    fresh = [e for e in entries if (e["word"], e.get("pos")) not in seen]
    if fresh:
        rows = sorted(current + fresh, key=lambda e: (e["word"], e.get("pos") or ""))
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(fresh)


def excluded(card: dict, exclusions: dict) -> bool:
    return (card["word"], None) in exclusions or (card["word"], card["pos"] or None) in exclusions


def _lines(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def _deck_pos(definition: str, levels: dict[str, str]) -> str:
    """A CEFR row is a candidate, not evidence that this card uses that sense."""
    gloss = definition.lower()
    explicit = re.match(r"^(?:a|an) (\w+) (?:used|meaning|that)\b", gloss)
    if explicit and explicit[1] in POS:
        return explicit[1] if explicit[1] in levels else ""
    if gloss.startswith("to "):
        return "verb" if "verb" in levels else ""
    if gloss.startswith(("a ", "an ", "the ")) and "noun" in levels:
        return "noun"
    if len(levels) == 1 and "verb" not in levels:
        return next(iter(levels))
    return ""


def iter_words(root: Path) -> Iterator[dict]:
    """Yield one card per case-insensitive headword, complete deck cards first.

    Keep punctuation (e.g. 'a.m.' is distinct from 'am'). The importing service
    decides which spellings it supports. Never splice translations from another
    sense into a card. Empty fields are candidates for subsequent enrichment.
    """
    data = root / "ai-service/data"
    cards: dict[str, dict[str, str]] = {}

    def card(title: str, source: str) -> dict[str, str]:
        word = " ".join(title.lower().split())
        if not word:
            raise ValueError(f"Empty headword in {source}")
        if word not in cards:
            cards[word] = dict(
                word=word,
                source=source,
                definition="",
                pronunciation="",
                level="",
                pos="",
                **dict.fromkeys(LOCALES, ""),
            )
        return cards[word]

    deck = root / "scripts/categorized_words_final.json"
    for row in json.loads(deck.read_text(encoding="utf-8")):
        # Rows added by enrich_vocabulary_deck keep their dictionary source and sense.
        item = card(row["word"], row.get("source") or deck.name)
        translations = row.get("translation") or {}
        if not item["definition"] and translations.get("en"):
            item.update(
                reviewed=True,
                replaces=(row.get("replaces") or "").strip(),
                definition=translations["en"].strip(),
                pronunciation=(row.get("phonetic") or "").strip(),
                pos=row.get("pos") if row.get("pos") in POS else "",
                level=row.get("level") or "",
                definitions=translations.get("definitions") or {},
                examples=translations.get("examples") or [],
                **{key: (translations.get(key) or "").strip() for key in LOCALES},
            )

        # This export sometimes stores an English example in the vi slot.
        if item["vi"].isascii() and len(item["vi"].split()) > 3:
            item["vi"] = ""

    # KG keywords are unescaped mixtures of glosses, translations and labels.
    # Use structured dictionary records below instead of splitting on commas.
    for name in (
        "07_vocabulary_anki.json",
        "13_cefrj_vocabulary.json",
        "10_collocations.json",
        "11_idioms.json",
    ):
        for entry in json.loads((data / "kg" / name).read_text(encoding="utf-8"))["concepts"]:
            item = card(entry["title"], name)
            item["level"] = item["level"] or entry["level"]
            if item["source"] == name and name.startswith(("10_", "11_")):
                item["pos"] = "phrase"

    profile = data / "lexicon/cefr_vocabulary.jsonl"
    profiles: dict[str, dict[str, str]] = {}
    for row in sorted(_lines(profile), key=lambda r: r["cefr"]):
        item = card(row["word"], profile.name)
        options = profiles.setdefault(item["word"], {})
        if row["pos"] in POS:
            options.setdefault(row["pos"], row["cefr"])
    for word, levels in profiles.items():
        item = cards[word]
        if item["definition"] and not item["pos"]:
            item["pos"] = _deck_pos(item["definition"], levels)
        elif not item["pos"]:
            item["pos"] = next(iter(levels), "")
        item["level"] = levels.get(item["pos"], item["level"])

    def fill_reference(item: dict[str, str], entries: list[dict], source: str) -> None:
        if item["definition"]:
            return
        for entry in entries:
            pos = ALIASES.get(entry["pos"], entry["pos"])
            if pos not in POS or (item["pos"] and pos != item["pos"]):
                continue
            if not entry["glosses"]:
                continue
            # Even within a POS, the Vietnamese list can refer to another
            # meaning. Translate against this one selected gloss instead.
            item.update(
                definition=entry["glosses"][0].strip(),
                pos=pos,
                source=source,
                pronunciation=(entry.get("ipa") or "").strip(),
            )
            return

    for row in _lines(data / "corpora/kaikki_reference/entries.jsonl"):
        fill_reference(card(row["word"], "kaikki_reference"), row["entries"], "kaikki_reference")

    for row in _lines(data / "corpora/wiktionary_reference/entries.jsonl"):
        item = card(row["word"], "wiktionary_reference")
        item["level"] = item["level"] or row.get("kg_level") or ""
        entries = [
            {"pos": pos.lower(), "glosses": fields.get("definitions", [])}
            for pos, fields in row["pos"].items()
        ]
        fill_reference(item, entries, "wiktionary_reference")

    exclusions = load_exclusions(root / EXCLUSIONS)
    yield from (c for c in cards.values() if not excluded(c, exclusions))


if __name__ == "__main__":
    words = list(iter_words(Path(__file__).resolve().parents[2]))
    print(
        json.dumps(
            {
                "unique": len(words),
                "defined": sum(bool(w["definition"]) for w in words),
                "seven_fields_present": sum(
                    all(w[k] for k in ("definition", *LOCALES)) for w in words
                ),
                "pronunciation": sum(bool(w["pronunciation"]) for w in words),
                "by_source": Counter(w["source"] for w in words),
            },
            indent=2,
        )
    )
