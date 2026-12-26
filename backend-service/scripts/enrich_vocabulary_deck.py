"""Grow and review scripts/categorized_words_final.json with any LLM CLI.

`status` counts what is left, `plan DIR` writes prompt batches, `apply DIR` merges every
DIR/*.result.json that passes the same validation as the Groq enrichment. No DB, no network:
the LLM run happens between the two steps, outside this script, so bulk work does not spend
the Groq quota chat uses. See docs/vocabulary-live.md.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from app.services.vocabulary_translation import (
    LOCALES,
    build_prompt,
    merge_result,
    missing_parts,
)
from scripts.sync_vocabulary import SENSE_KEYS, eligible
from scripts.vocabulary_sources import (
    EXCLUSIONS,
    POS,
    REFERENCE_SOURCES,
    _lines,
    add_exclusions,
    iter_words,
)

ROOT = Path(__file__).resolve().parents[2]
DECK = ROOT / "scripts/categorized_words_final.json"
EXCLUDED = ROOT / EXCLUSIONS
TOPICS = (
    "general", "daily_life", "society", "business", "health", "nature", "technology",
    "education", "arts", "science", "travel", "food", "sports",
)
KINDS = ("new", "fix", "pos", "ipa", "sense")
SIZES = {"new": 80, "fix": 80, "pos": 300, "ipa": 300, "sense": 60}
IPA = re.compile(r"/[^/\s][^/]{0,97}/")
_ANSWER = "Answer with JSON only"
NEW_RULES = (
    f'Also return "topic": the best fit among {list(TOPICS)}, and "keep": false when the '
    "definition is an archaic, obsolete, offensive or very rare sense that a learner at that "
    "level would not need, else true.\n"
)
SENSE_RULES = (
    'Also return "common": true when the input definition is the most common, everyday '
    "meaning of the word in that part of speech, the one a learner should learn first; false "
    "when it is a rare, technical, archaic, historical, regional, slang or offensive sense while "
    "a more common one exists, or not a real definition ('Synonym of X', 'Used with X'). Do not "
    "flag a correct definition only because it is worded formally. When common is false, "
    'ignore the input definition: "definition" is a short learner definition of the most common '
    'meaning in the SAME part of speech, and "example", "gloss" and "definition_translation" '
    'describe that new definition. When common is true, return "" for every other field.\n'
)
POS_PROMPT = (
    "You are a lexicographer. Each item is an English headword with the English definition "
    "and Vietnamese gloss of ONE sense. Return the part of speech of that sense, chosen from "
    'the item\'s "options". Use "phrase" only for multi-word expressions.\n'
    'Answer with JSON only: {"items": [{"id": ..., "part_of_speech": ...}]}\n\nInput:\n'
)


IPA_PROMPT = (
    "You are a phonetician. Give the standard IPA transcription of each English headword "
    "(British English, stress marks, between slashes, e.g. /ˈwɔːtə/; for a phrase, the whole "
    'phrase). Answer with JSON only: {"items": [{"id": ..., "ipa": ...}]}\n\nInput:\n'
)


def _locale_schema() -> dict:
    return {
        "type": "object",
        "properties": {k: {"type": "string"} for k in LOCALES},
        "required": list(LOCALES),
        "additionalProperties": False,
    }


def schema(kind: str) -> dict:
    """Strict JSON schema for `codex exec --output-schema` and `agy --json-schema`."""
    if kind == "pos":
        fields = {"id": {"type": "string"}, "part_of_speech": {"type": "string", "enum": sorted(POS)}}
    elif kind == "ipa":
        fields = {"id": {"type": "string"}, "ipa": {"type": "string"}}
    else:
        fields = {
            "id": {"type": "string"},
            **({"common": {"type": "boolean"}} if kind == "sense" else {}),
            "definition": {"type": "string"},
            "example": {"type": "string"},
            "gloss": _locale_schema(),
            "definition_translation": _locale_schema(),
        }
        if kind == "new":
            fields["topic"] = {"type": "string", "enum": list(TOPICS)}
            fields["keep"] = {"type": "boolean"}
    item = {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}},
            "required": ["items"], "additionalProperties": False}


def english_vi(text: str) -> bool:
    """The export put English example sentences in some vi slots (same rule as iter_words)."""
    return text.isascii() and len(text.split()) > 3


def needs_fix(row: dict) -> bool:
    tr = row.get("translation") or {}
    en = tr.get("en") or ""
    # The same gaps the import gate refuses: glosses, translated definitions, an example.
    return english_vi(tr.get("vi") or "") or bool(missing_parts(en, tr, row["word"]))


def load_deck() -> list[dict]:
    return json.loads(DECK.read_text(encoding="utf-8"))


def save_deck(deck: list[dict]) -> None:
    tmp = DECK.with_suffix(".tmp")
    tmp.write_text(json.dumps(deck, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(DECK)


def key(word: str) -> str:
    return " ".join(word.lower().split())


def pos_options() -> dict[str, list[str]]:
    options: dict[str, set[str]] = {}
    for row in _lines(ROOT / "ai-service/data/lexicon/cefr_vocabulary.jsonl"):
        if row["pos"] in POS:
            options.setdefault(key(row["word"]), set()).add(row["pos"])
    return {w: sorted(p) for w, p in options.items()}


def work(deck: list[dict]) -> dict[str, list[dict]]:
    """What is still missing: absent eligible headwords, broken glosses, untyped deck cards."""
    have = {key(r["word"]) for r in deck}
    cards = {c["word"]: c for c in iter_words(ROOT)}
    options = pos_options()
    jobs: dict[str, list[dict]] = {kind: [] for kind in KINDS}
    for card in cards.values():
        if card["word"] not in have and eligible(card):
            jobs["new"].append({
                "id": card["word"], "word": card["word"], "part_of_speech": card["pos"],
                "definition": card["definition"], "translation": {},
            })
    for row in deck:
        tr = row.get("translation") or {}
        if needs_fix(row):
            jobs["fix"].append({
                "id": key(row["word"]), "word": row["word"], "part_of_speech": row.get("pos", ""),
                "definition": tr.get("en") or "", "translation": {},
            })
        if not (row.get("phonetic") or "").strip():
            jobs["ipa"].append({"id": key(row["word"]), "word": row["word"]})
        if not row.get("sense_checked") and tr.get("en") and not needs_fix(row):
            jobs["sense"].append({
                "id": key(row["word"]), "word": row["word"],
                "part_of_speech": row.get("pos") or cards.get(key(row["word"]), {}).get("pos", ""),
                "definition": tr["en"], "translation": {},
                # Dictionary glosses first: their first sense is often a rare one.
                "_order": (row.get("source") not in REFERENCE_SOURCES, row.get("index", 0)),
            })
        if not cards.get(key(row["word"]), {}).get("pos"):
            jobs["pos"].append({
                "id": key(row["word"]), "word": row["word"], "definition": tr.get("en") or "",
                "vi": "" if english_vi(tr.get("vi") or "") else tr.get("vi") or "",
                "options": options.get(key(row["word"])) or sorted(POS),
            })
    jobs["sense"].sort(key=lambda job: job.pop("_order"))
    return jobs


def status() -> dict:
    deck = load_deck()
    counts = {kind: len(rows) for kind, rows in work(deck).items()}
    counts["sense_checked"] = sum(bool(r.get("sense_checked")) for r in deck)
    counts["deck"] = len(deck)
    print(json.dumps(counts))
    return counts


def prompt(kind: str, rows: list[dict]) -> str:
    if kind in ("pos", "ipa"):
        head = POS_PROMPT if kind == "pos" else IPA_PROMPT
        return head + json.dumps(rows, ensure_ascii=False)
    text = build_prompt(rows)
    assert _ANSWER in text
    rules = {"new": NEW_RULES, "sense": SENSE_RULES}.get(kind, "")
    return text.replace(_ANSWER, rules + _ANSWER, 1)


def plan(out: Path, limit: int | None, kinds: tuple[str, ...] = KINDS) -> None:
    out.mkdir(parents=True, exist_ok=True)
    if any(out.glob("*.rows.json")):
        raise SystemExit(f"{out} already holds batches; plan into an empty directory")
    jobs = work(load_deck())
    for kind, rows in jobs.items():
        if kind not in kinds:
            continue
        rows = rows[:limit] if limit else rows
        (out / f"schema-{kind}.json").write_text(json.dumps(schema(kind)), encoding="utf-8")
        size = SIZES[kind]
        for n, start in enumerate(range(0, len(rows), size)):
            batch = rows[start : start + size]
            stem = out / f"{kind}-{n:03d}"
            stem.with_suffix(".rows.json").write_text(
                json.dumps(batch, ensure_ascii=False), encoding="utf-8"
            )
            stem.with_suffix(".prompt.txt").write_text(prompt(kind, batch), encoding="utf-8")
    print(json.dumps({k: len(v) for k, v in jobs.items()}))


def _answers(path: Path) -> dict[str, dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = data.get("items", []) if isinstance(data, dict) else data
    return {key(str(i["id"])): i for i in items if isinstance(i, dict) and "id" in i}


def apply(out: Path) -> dict[str, int]:
    deck = load_deck()
    by_word = {key(r["word"]): r for r in deck}
    options = pos_options()
    cards = {c["word"]: c for c in iter_words(ROOT)}
    stats = dict.fromkeys(
        ("added", "rejected", "incomplete", "fixed", "typed", "voiced", "invalid", "confirmed",
         "resensed"), 0
    )
    today = date.today().isoformat()
    next_index = max((r.get("index", 0) for r in deck), default=0) + 1
    rejected: list[dict] = []
    for result in sorted(out.glob("*.result.json")):
        kind = result.name.split("-", 1)[0]
        rows = json.loads(result.with_name(result.name.replace(".result.", ".rows.")).read_text())
        answers = _answers(result)
        for job in rows:
            answer = answers.get(job["id"])
            row = by_word.get(job["id"])
            current = row["translation"].get("en") if row else cards.get(job["id"], {}).get("definition")
            if answer is None or job.get("definition", current) != current:
                # No answer, or the sense changed since plan: never pin it to another meaning.
                stats["invalid"] += 1
            elif kind == "new" and row is None:
                card = cards[job["id"]]
                if answer.get("keep") is False:
                    stats["rejected"] += 1
                    # Recorded, so the next plan does not offer the same sense again.
                    rejected.append({"word": card["word"], "pos": card["pos"] or None,
                                     "reason": "deck review: rare, archaic or offensive sense"})
                    continue
                _, tr = merge_result(card["definition"], {}, answer, False, card["word"])
                if not all(tr.get(k) for k in LOCALES):
                    stats["incomplete"] += 1
                    continue
                topic = answer.get("topic")
                row = {
                    "word": card["word"], "definition": tr["vi"],
                    "example": (tr.get("examples") or [""])[0],
                    "phonetic": card["pronunciation"], "audios": "", "images": "",
                    "index": next_index, "tags": topic if topic in TOPICS else "general",
                    "pos": card["pos"], "level": card["level"], "source": card["source"],
                    "translation": {"en": card["definition"], **tr},
                    # The keep decision above is the sense review.
                    "sense_checked": today,
                }
                next_index += 1
                deck.append(row)
                by_word[job["id"]] = row
                stats["added"] += 1
            elif kind == "fix" and row is not None and needs_fix(row):
                old = dict(row["translation"])
                if english_vi(old.get("vi") or ""):
                    old.pop("vi")
                _, tr = merge_result(old.get("en") or "", old, answer, False, row["word"])
                tr.setdefault("vi", row["translation"].get("vi", ""))
                if row.get("definition") == row["translation"].get("vi") and tr.get("vi"):
                    row["definition"] = tr["vi"]
                row["translation"] = tr
                stats["fixed" if not needs_fix(row) else "incomplete"] += 1
            elif kind == "sense" and row is not None and not row.get("sense_checked"):
                if answer.get("common") is True:
                    row["sense_checked"] = today
                    stats["confirmed"] += 1
                    continue
                new = (answer.get("definition") or "").strip()
                _, tr = merge_result(new, {}, answer, False, row["word"])
                if answer.get("common") is not False or missing_parts(new, tr, row["word"]):
                    stats["incomplete"] += 1  # left unchecked: the next plan offers it again
                    continue
                kept = {k: v for k, v in row["translation"].items() if k not in SENSE_KEYS}
                # sync_vocabulary swaps the sense only where the DB still holds this one.
                row["replaces"] = current.strip()
                row["translation"] = {"en": new, **tr, **kept}
                row["definition"], row["example"] = tr["vi"], tr["examples"][0]
                if not row.get("pos") and job.get("part_of_speech") in POS:
                    # The POS was inferred from the old wording; the new one may not yield it.
                    row["pos"] = job["part_of_speech"]
                row["sense_checked"] = today
                stats["resensed"] += 1
            elif kind == "ipa" and row is not None and not (row.get("phonetic") or "").strip():
                ipa = (answer.get("ipa") or "").strip()
                if IPA.fullmatch(ipa):
                    row["phonetic"] = ipa
                    stats["voiced"] += 1
                else:
                    stats["invalid"] += 1
            elif kind == "pos" and row is not None and not row.get("pos"):
                pos = answer.get("part_of_speech")
                allowed = options.get(job["id"]) or POS
                if pos in allowed and (pos != "phrase" or " " in job["id"]):
                    row["pos"] = pos
                    stats["typed"] += 1
                else:
                    stats["invalid"] += 1
    save_deck(deck)
    add_exclusions(EXCLUDED, rejected)
    print(json.dumps(stats))
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("status", "plan", "apply"))
    parser.add_argument("dir", type=Path, nargs="?", help="batch directory (plan, apply)")
    parser.add_argument("--limit", type=int, help="plan at most this many rows per kind")
    parser.add_argument("--kinds", default=",".join(KINDS), help="plan only these kinds")
    args = parser.parse_args()
    if args.step == "status":
        status()
    elif args.dir is None:
        parser.error(f"{args.step} needs a batch directory")
    elif args.step == "plan":
        kinds = tuple(k for k in args.kinds.split(",") if k)
        if unknown := set(kinds) - set(KINDS):
            parser.error(f"unknown kinds: {sorted(unknown)}")
        plan(args.dir, args.limit, kinds)
    else:
        apply(args.dir)


if __name__ == "__main__":
    main()
