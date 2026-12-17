"""Definition and example for each lesson word: seed, then reference, then model.

What the model writes is checked here; the prompt is only a request. A word that
still has no usable sheet is swapped for the next spare, never given filler text.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace

import httpx

from api.models.content_agent import NormalizedSourceRecord
from api.services.cefr_lexicon import LEVELS, _candidates, lookup
from api.services.content_agent.planner import InsufficientVocabularyError, PlannedLesson

Call = Callable[[str], Awaitable[dict]]

# The model thinking aloud inside a field ("Wait, 'visit' a cake is incorrect...").
# Learners see these fields, and in production every item that carried such a
# note was itself wrong (a pair "polite:rude", "can I visit this cake?").
DELIBERATION = re.compile(
    r"\blet's (?:refine|adjust|change|fix|rewrite|re-write|make it|use clear)\b"
    r"|\bactually,|\bwait,|\bon second thought\b|\bhmm\b"
    r"|\bthe (?:rule|schema|prompt|instructions?) (?:says|said|requires)\b",
    re.I,
)

EXAMPLE_WORDS = {"A1": (4, 12), "A2": (4, 15), "B1": (5, 20)}
_LONGEST_EXAMPLE = (6, 25)
DEFINITION_CHARS = (10, 200)
MAX_HARD_WORDS_IN_EXAMPLE = 1
MAX_HARD_WORDS_IN_DEFINITION = 2


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z]+(?:'[a-z]+)?", text.lower())


def _uses(tokens: list[str], word: str) -> bool:
    """The word or phrase appears, regular endings allowed."""
    parts = _tokens(word)
    return bool(parts) and any(
        all(part in _candidates(token) for part, token in zip(parts, tokens[i:]))
        for i in range(len(tokens) - len(parts) + 1)
    )


def _above_level(tokens: list[str], level: str, word: str) -> list[str]:
    own = set(_tokens(word))
    limit = LEVELS.index(level)
    return [
        token
        for token in tokens
        if not own & set(_candidates(token))
        and (found := lookup(token))
        and LEVELS.index(found) > limit
    ]


def example_problems(example: str, word: str, level: str) -> list[str]:
    tokens = _tokens(example)
    low, high = EXAMPLE_WORDS.get(level, _LONGEST_EXAMPLE)
    problems = []
    if not _uses(tokens, word):
        problems.append(f"the example does not use '{word}'")
    if not low <= len(tokens) <= high:
        problems.append(f"the example has {len(tokens)} words; write {low}-{high}")
    hard = _above_level(tokens, level, word)
    if len(hard) > MAX_HARD_WORDS_IN_EXAMPLE:
        problems.append(f"the example is above {level}: {', '.join(hard)}")
    if DELIBERATION.search(example):
        problems.append("the example contains your own notes")
    return problems


def definition_problems(definition: str, word: str, level: str) -> list[str]:
    tokens = _tokens(definition)
    low, high = DEFINITION_CHARS
    problems = []
    if not low <= len(definition) <= high:
        problems.append(f"the definition must be {low}-{high} characters")
    if _uses(tokens, word):
        problems.append(f"the definition repeats '{word}'")
    hard = _above_level(tokens, level, word)
    if len(hard) > MAX_HARD_WORDS_IN_DEFINITION:
        problems.append(f"the definition is above {level}: {', '.join(hard)}")
    if DELIBERATION.search(definition):
        problems.append("the definition contains your own notes")
    return problems


_CHECKS = {"definition": definition_problems, "example": example_problems}


def _borrowed_example(record: NormalizedSourceRecord) -> bool:
    entries = (record.lineage or {}).get("enrichment", [])
    return any("example" in entry.get("fields", []) for entry in entries)


def _missing(record: NormalizedSourceRecord, level: str) -> list[str]:
    fields = []
    if not (record.definition or "").strip():
        fields.append("definition")
    # A dictionary's example may be far above level; the admin's own is kept as is.
    if not (record.example or "").strip() or (
        _borrowed_example(record)
        and example_problems(record.example or "", record.word or "", level)
    ):
        fields.append("example")
    return fields


def _prompt(rows: list[dict], level: str, topic: str) -> str:
    low, high = EXAMPLE_WORDS.get(level, _LONGEST_EXAMPLE)
    return f"""Write dictionary entries for English learners at CEFR {level}. Topic: {topic.replace('_', ' ')}.
For each word return only the fields listed in "write". Keep every other word at {level} or easier.
- definition: {DEFINITION_CHARS[0]}-{DEFINITION_CHARS[1]} characters, never containing the word itself.
- example: one natural sentence of {low}-{high} words that uses the word (a regular ending is fine),
  in the same sense as the definition.
Fix every problem listed in "problems".
Return JSON: {{"words": [{{"word": "...", "definition": "...", "example": "..."}}]}}
WORDS (JSON): {json.dumps(rows, ensure_ascii=False)}"""


async def _fill(
    records: list[NormalizedSourceRecord],
    *,
    level: str,
    topic: str,
    call: Call | None,
    model: str | None,
) -> list[NormalizedSourceRecord]:
    wanted = {r.record_id: _missing(r, level) for r in records}
    written: dict[str, dict[str, str]] = {r.record_id: {} for r in records}
    problems: dict[str, list[str]] = {}

    for _attempt in range(2):
        pending = {
            r.record_id: fields
            for r in records
            if (fields := [f for f in wanted[r.record_id] if f not in written[r.record_id]])
        }
        if not pending or call is None:
            break
        rows = [
            {
                "word": r.word,
                "part_of_speech": r.part_of_speech.value,
                "write": pending[r.record_id],
                **({"definition": r.definition} if r.definition else {}),
                **({"problems": problems[r.record_id]} if r.record_id in problems else {}),
            }
            for r in records
            if r.record_id in pending
        ]
        try:
            reply = await call(_prompt(rows, level, topic))
            items = {
                str(item["word"]).casefold(): item
                for item in reply["words"]
                if isinstance(item, dict)
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            if any("definition" in fields for fields in pending.values()):
                # Not the words' fault: fail the step so the job retries it.
                raise RuntimeError(f"word definitions unavailable: {exc}") from exc
            break
        for r in records:
            item = items.get((r.word or "").casefold(), {})
            for name in pending.get(r.record_id, []):
                text = str(item.get(name) or "").strip()
                found = _CHECKS[name](text, r.word or "", level)
                if found:
                    problems.setdefault(r.record_id, []).extend(found)
                else:
                    written[r.record_id][name] = text

    filled = []
    for r in records:
        update = written[r.record_id]
        if not update:
            filled.append(r)
            continue
        lineage = dict(r.lineage or {})
        if "example" in update and "enrichment" in lineage:
            lineage["enrichment"] = [
                {**entry, "fields": [f for f in entry.get("fields", []) if f != "example"]}
                for entry in lineage["enrichment"]
            ]
        lineage["generated"] = {"fields": sorted(update), "model": model}
        filled.append(r.model_copy(update={**update, "lineage": lineage}))
    return filled


def _take_spare(
    spares: list[NormalizedSourceRecord], level: str, used: set[str]
) -> NormalizedSourceRecord | None:
    for index, spare in enumerate(spares):
        word = (spare.word or "").casefold()
        if spare.declared_cefr and spare.declared_cefr.value == level and word not in used:
            used.add(word)
            return spares.pop(index)
    return None


async def complete_vocabulary(
    lesson: PlannedLesson,
    spares: list[NormalizedSourceRecord],
    *,
    call: Call | None,
    model: str | None = None,
) -> tuple[PlannedLesson, list[str]]:
    """The lesson with every word defined; `spares` loses the words taken from it."""
    level = lesson.level.value
    words = list(lesson.vocabulary)
    used = {(r.word or "").casefold() for r in words}
    notes: list[str] = []
    todo = list(range(len(words)))
    while todo:
        filled = await _fill(
            [words[i] for i in todo], level=level, topic=lesson.topic, call=call, model=model
        )
        again = []
        for i, record in zip(todo, filled):
            words[i] = record
            # Without a model there is nobody to write an example, so none is required.
            if record.definition and (record.example or call is None):
                continue
            spare = _take_spare(spares, level, used)
            if spare is None:
                continue
            notes.append(
                f"replaced '{record.word}' with '{spare.word}': no usable definition or example"
            )
            words[i] = spare
            again.append(i)
        todo = again

    undefined = [r.word or "" for r in words if not (r.definition or "").strip()]
    if undefined:
        raise InsufficientVocabularyError(
            f"no definition for: {', '.join(undefined)}. Add definitions in the CSV or "
            "select a reference dictionary"
        )
    return replace(lesson, vocabulary=tuple(words)), notes
