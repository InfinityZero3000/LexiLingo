"""Reading lessons from one pinned open passage.

The excerpt is the source: every question must be answerable from it, quote the sentence that
answers it, and survive a second model that answers blind. The explanation shown to the learner
is that quote, never model prose. Nothing here touches the database.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from app.models.course import base_type_for, exercise_shape_problems
from app.services.ielts_paper_builder import PassageSource, count_words, normalize_text
from app.services.passage_source import PassageRefused, evidence_in_passage

PROMPT_VERSION = "reading-lesson-v1"
VERIFY_METHOD = "blind-evidence-v1"
# What one reading question may carry (mirrors ai-service item_rules.MAX_PASSAGE_WORDS: the
# passage travels inside every question, and the content gate rejects longer ones).
MAX_EXCERPT_WORDS = {"A1": 60, "A2": 80, "B1": 120, "B2": 160}
# The limit counts the whole question: the excerpt, "True or false:" and the question itself.
QUESTION_ROOM = 30
MIN_EXCERPT_WORDS = 25
MIN_VERIFIED_ITEMS = 4
WANTED_ITEMS = 7
SENTENCE = re.compile(r"(?<=[.!?])\s+")
BAD_OPTION = re.compile(r"\b(all|none) of the above\b|\bboth [a-z] and [a-z]\b", re.I)
# "Where do penguins NOT live?" has a negative key the passage never states, so a
# blind model and a learner can both be right about a different answer.
NEGATION = re.compile(r"\b(not|never|no)\b|n't\b", re.I)
NEGATED_QUESTION = re.compile(r"\b(not|never|except|least)\b|n't\b", re.I)

SYSTEM = (
    "You write reading-comprehension questions for an English learning app. Use ONLY the passage "
    "you are given. Reply with one JSON object and nothing else."
)


Lint = Callable[[str, list], Awaitable[list | None]]
# Messages of the length and vocabulary rules, the two a shorter excerpt can cure.
EXCERPT_RULES = ("words above", "the question has")


def sentences_of(paragraphs: list[str]) -> list[str]:
    return [s for paragraph in paragraphs for s in SENTENCE.split(paragraph.strip()) if s]


def excerpt(paragraphs: list[str], level: str, *, drop_last: int = 0) -> str:
    """Leading whole sentences that fit the level's passage limit, less `drop_last` sentences."""
    limit = MAX_EXCERPT_WORDS.get(level)
    if limit is None:
        raise PassageRefused(f"no reading limit for level {level}")
    limit -= QUESTION_ROOM
    kept: list[str] = []
    total = 0
    for sentence in sentences_of(paragraphs):
        words = count_words(sentence)
        if total + words > limit:
            break
        kept.append(sentence)
        total += words
    kept = kept[: len(kept) - drop_last] if drop_last else kept
    total = sum(count_words(s) for s in kept)
    if total < MIN_EXCERPT_WORDS:
        raise PassageRefused(f"only {total} words fit under {limit}; need {MIN_EXCERPT_WORDS}")
    return " ".join(kept)


async def fit_excerpt(paragraphs: list[str], level: str, lint: Lint | None) -> str:
    """The longest excerpt whose passage passes the vocabulary and length rules, shortening a
    sentence at a time. Without a linter (or when it cannot answer) the length limit is all there is."""
    drop = 0
    while True:
        passage = excerpt(paragraphs, level, drop_last=drop)
        probe = {
            "ui_type": "reading_comprehension",
            "question": f"{passage} What is this text about?",
            "options": ["a", "b", "c"],
            "correct_answer": "a",
        }
        results = await lint(level, [probe]) if lint else None
        if not results:
            return passage
        if not any(rule in message for message in results[0].get("blocking", []) for rule in EXCERPT_RULES):
            return passage
        drop += 1


def generation_prompt(passage: str, level: str) -> str:
    return (
        f"CEFR level of the learner: {level}\n\nPASSAGE:\n{passage}\n\n"
        f"Write {WANTED_ITEMS} questions a {level} learner can answer from the passage alone: "
        "5 multiple choice and 2 true/false.\n"
        "- Every question needs an 'evidence': an exact quotation (at least 3 words) copied from the passage.\n"
        "- Multiple choice: one sentence ending in '?', 3 or 4 short different options, exactly one correct, "
        "no 'all/none of the above'. Wrong options must be clearly wrong from the passage.\n"
        "- True/false: one statement; 'answer' is \"True\" or \"False\". Make about half of them False by "
        "changing a fact from the passage.\n"
        "- Plain words a learner at this level knows. Never refer to 'the passage' or 'the text' in the question.\n"
        'Return {"items":[{"type":"mcq","question":"...?","options":["..."],"answer":"<an option>","evidence":"..."},'
        '{"type":"true_false","statement":"...","answer":"True","evidence":"..."}]}'
    )


def verification_prompt(passage: str, items: list[dict]) -> str:
    lines = []
    for item in items:
        entry = {"id": item["id"], "question": item.get("question") or item.get("statement")}
        if item["type"] == "mcq":
            entry["options"] = item["options"]
        else:
            entry["options"] = ["True", "False"]
        lines.append(json.dumps(entry, ensure_ascii=False))
    return (
        f"PASSAGE:\n{passage}\n\nQUESTIONS (one JSON object per line):\n" + "\n".join(lines)
        + "\n\nAnswer every question yourself from the passage alone, choosing one of its options exactly. "
        "'evidence' must be an exact quotation copied from the passage that supports your answer.\n"
        "For multiple choice, 'supported' lists EVERY option the passage supports (usually one). "
        'Return {"results":[{"id":<id>,"answer":"<option>","supported":["<option>"],"evidence":"<quote>"}]}'
    )


def _stable_id(*parts: object) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:20]


def clean_items(raw: Any, passage: str) -> list[dict]:
    """Structurally valid, deduplicated items whose quoted evidence really occurs in the passage."""
    items: list[dict] = []
    seen: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not evidence_in_passage(str(entry.get("evidence") or ""), passage):
            continue
        kind = entry.get("type")
        answer = str(entry.get("answer") or "").strip()
        if kind == "mcq":
            question = " ".join(str(entry.get("question") or "").split())
            options = [" ".join(str(o).split()) for o in entry.get("options") or []]
            if (
                not question.endswith("?")
                or count_words(question) > 25
                or not 3 <= len(options) <= 4
                or len({normalize_text(o) for o in options}) != len(options)
                or answer not in options
                or any(BAD_OPTION.search(o) for o in options)
                or NEGATED_QUESTION.search(question)
            ):
                continue
            item = {"type": "mcq", "question": question, "options": options, "answer": answer}
        elif kind == "true_false":
            statement = " ".join(str(entry.get("statement") or "").split())
            if not statement or count_words(statement) > 25 or answer not in ("True", "False"):
                continue
            # A False statement made by deleting "not" from the passage is a negation trap, not a fact.
            if answer == "False" and NEGATION.search(str(entry["evidence"])):
                continue
            item = {"type": "true_false", "statement": statement, "answer": answer}
        else:
            continue
        key = normalize_text(item.get("question") or item["statement"])
        # One question per sentence of evidence: two questions on the same fact add nothing.
        fact = normalize_text(str(entry["evidence"]))
        if key in seen or fact in seen:
            continue
        seen.update((key, fact))
        item["evidence"] = str(entry["evidence"]).strip()
        item["id"] = _stable_id(passage, key)
        items.append(item)
    return items


def agrees(item: dict, verdict: dict, passage: str) -> bool:
    given = str(verdict.get("answer") or "").strip()
    if normalize_text(given) != normalize_text(item["answer"]):
        return False
    if item["type"] == "mcq":
        # A second option the passage also supports makes the key one of two right answers.
        supported = {normalize_text(str(o)) for o in verdict.get("supported") or [given]}
        if supported != {normalize_text(item["answer"])}:
            return False
    return evidence_in_passage(str(verdict.get("evidence") or ""), passage)


def to_exercise(item: dict, passage: str) -> dict:
    """The learner-facing exercise; the explanation is the passage's own sentence."""
    if item["type"] == "mcq":
        ui_type, question = "reading_comprehension", f"{passage} {item['question']}"
        options = item["options"]
    else:
        ui_type, question = "true_or_false", f"{passage} True or false: {item['statement']}"
        options = ["True", "False"]
    return {
        "id": item["id"],
        "ui_type": ui_type,
        "type": base_type_for(ui_type),
        "question": question,
        "options": options,
        "correct_answer": item["answer"],
        "explanation": f'The text says: "{item["evidence"]}"',
    }


def gap_exercise(passage: str) -> dict | None:
    """One typed gap from the passage's own words: answer verbatim, first two letters and length shown
    so that a near word ("motion" for "movement") does not also fit. A middling lowercase word, not the longest
    and never a name ("Solanum" was a gap once)."""
    for sentence in SENTENCE.split(passage):
        words = re.findall(r"[A-Za-z']+", sentence)
        if not 8 <= len(words) <= 25:
            continue
        for candidate in sorted(words[2:], key=lambda w: (abs(len(w) - 6), w)):
            if 5 <= len(candidate) <= 9 and sentence.count(candidate) == 1 and candidate.isalpha() and candidate.islower():
                return {
                    "id": _stable_id(passage, "gap"),
                    "ui_type": "fill_in_the_blank",
                    "type": base_type_for("fill_in_the_blank"),
                    "question": (
                        f'{sentence.replace(candidate, "{blank}", 1)} '
                        f'(starts with "{candidate[:2].lower()}", {len(candidate)} letters)'
                    ),
                    "options": [],
                    "correct_answer": candidate,
                    "explanation": f'The text says: "{sentence}"',
                }
    return None


async def build_lesson(
    chat: Any, source: PassageSource, paragraphs: list[str], level: str, lint: Lint | None = None
) -> dict:
    """Exercises and evidence for one lesson, or PassageRefused when too few items survive."""
    passage = await fit_excerpt(paragraphs, level, lint)
    reply = await chat.complete_json(system=SYSTEM, user=generation_prompt(passage, level), label=f"{source.id} write")
    items = clean_items(reply.get("items"), passage)
    if items:
        check = await chat.complete_json(
            system=SYSTEM, user=verification_prompt(passage, items), label=f"{source.id} verify"
        )
        verdicts = {v.get("id"): v for v in check.get("results") or [] if isinstance(v, dict)}
        items = [i for i in items if i["id"] in verdicts and agrees(i, verdicts[i["id"]], passage)]
    if len(items) < MIN_VERIFIED_ITEMS:
        raise PassageRefused(f"{source.id}: only {len(items)} questions survived the blind check; need {MIN_VERIFIED_ITEMS}")
    exercises = [to_exercise(i, passage) for i in items[:WANTED_ITEMS]]
    gap = gap_exercise(passage)
    flags: dict[str, list[str]] = {}
    if lint:
        checked = [*exercises, *([gap] if gap else [])]
        results = await lint(level, checked)
        if not results or len(results) != len(checked):
            # The publish gate counts an unanswered lint as a failure, so nothing is kept unchecked.
            raise PassageRefused(f"{source.id}: the item rules could not be checked")
        for exercise, result in zip(checked, results, strict=True):
            if result.get("blocking"):
                exercise["_drop"] = True
            elif result.get("warnings"):
                flags[exercise["id"]] = list(result["warnings"])
        exercises = [e for e in exercises if not e.pop("_drop", False)]
        if gap and gap.pop("_drop", False):
            gap = None
        if len(exercises) < MIN_VERIFIED_ITEMS:
            raise PassageRefused(f"{source.id}: only {len(exercises)} questions pass the item rules at {level}")
    verified = {e["id"]: "verified" for e in exercises}
    if gap:
        exercises.append(gap)
        verified[gap["id"]] = "unverifiable"
    problems = [p for e in exercises for p in exercise_shape_problems(e)]
    if problems:
        raise PassageRefused(f"{source.id}: malformed exercises: {'; '.join(problems[:3])}")
    verification = {"method": VERIFY_METHOD, "status": "verified", "exercises": verified}
    if flags:
        verification["flags"] = flags
    return {"passage": passage, "exercises": exercises, "verification": verification}
