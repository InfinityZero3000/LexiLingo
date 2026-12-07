"""Blind second pass: the model answers each choice, matching and word-order item
without the key or the explanation, and only agreeing exercises survive. Its
opinion on naturalness, level and topic is kept as a note for the reviewer only."""

from __future__ import annotations

import json
import logging
import random
import re
from collections.abc import Awaitable, Callable

from api.models.content_agent import ExerciseArtifact

logger = logging.getLogger(__name__)

METHOD = "blind-answer-v2"
_ISSUES = {
    "unnatural": "the second reading finds the English unnatural",
    "level": "the second reading finds it too hard for the level",
    "topic": "the second reading finds it off the lesson topic",
}
_PAIRS = "match_word_to_meaning"
_ORDER = "arrange_the_sentence"

# Free-form and similarity-graded answers have no single right reply, and a
# listen_and_choose key is whatever the app speaks aloud, so a model that cannot
# hear it can only guess.
UNVERIFIABLE_UI_TYPES: frozenset[str] = frozenset(
    {
        "short_writing_answer",
        "speaking_repeat",
        "pronunciation_practice",
        "listen_and_choose",
        "categorization",
        "cognitive_fluidity",
    }
)


class VerificationUnavailable(RuntimeError):
    """The blind pass could not be completed, so no key was checked."""


def is_verifiable(exercise: ExerciseArtifact) -> bool:
    if exercise.ui_type in UNVERIFIABLE_UI_TYPES:
        return False
    return len(exercise.options or []) >= (4 if exercise.ui_type == _PAIRS else 2)


def _key(exercise: ExerciseArtifact, index: int) -> str:
    return str(exercise.id) if exercise.id else f"#{index}"


def _norm(value: object) -> str:
    return " ".join(str(value).strip().lower().split())


def _words(text: object) -> list[str]:
    return re.findall(r"[a-z0-9']+", str(text).lower())


def _shuffled(item: ExerciseArtifact, values: list[str]) -> list[str]:
    """The same order every time for the same item, and never the stored one."""
    mixed = list(values)
    random.Random(item.id).shuffle(mixed)
    return mixed if mixed != values else mixed[1:] + mixed[:1]


def _shown(n: int, item: ExerciseArtifact) -> dict:
    options = list(item.options or [])
    if item.ui_type == _PAIRS:
        half = len(options) // 2
        return {"n": n, "match": options[:half], "meanings": _shuffled(item, options[half:])}
    if item.ui_type == _ORDER:
        return {"n": n, "task": "put these words in order", "words": _shuffled(item, options)}
    return {"n": n, "question": item.question, "options": options}


def verification_prompt(
    level: str, lesson_title: str, items: dict[int, ExerciseArtifact], topic: str = ""
) -> str:
    lines = [json.dumps(_shown(n, item), ensure_ascii=False) for n, item in items.items()]
    return (
        f"You are checking quiz questions for an English course (level {level}, lesson "
        f"'{lesson_title}', topic '{topic or lesson_title}'). Answer each one yourself; nothing "
        "tells you what the author intended, so decide from the language alone. A True/False "
        "question is about whether the statement is true.\n\nQUESTIONS (one JSON object per line):\n"
        + "\n".join(lines)
        + "\n\nEach answer takes the shape its question asks for:\n"
        '- question with "options": {"n":0,"index":2,"issues":[]} - "index" is the 0-based single '
        "correct option, or -1 if none or more than one is correct.\n"
        # Asked for indexes, the model copied the order it was shown.
        '- question with "match": {"n":1,"pairs":[["cat","an animal"],["car","a machine"]],'
        '"issues":[]} - every entry with its meaning, both copied exactly.\n'
        '- question with "words": {"n":2,"sentence":"I work at home.","issues":[]} - the words in '
        "the most natural order.\n"
        f'"issues" may hold "unnatural" (not natural English), "level" (too hard for {level}) or '
        '"topic" (not about the topic).\n'
        'Reply with one JSON object {"answers":[...]} and nothing else.'
    )


def _agrees(item: ExerciseArtifact, reply: dict) -> bool:
    options = list(item.options or [])
    if item.ui_type == _PAIRS:
        pairs = reply.get("pairs")
        if not isinstance(pairs, list):
            return False
        picked = [
            (_norm(pair[0]), _norm(pair[1]))
            for pair in pairs
            if isinstance(pair, list) and len(pair) == 2
        ]
        stored = [pair.split(":", 1) for pair in item.correct_answer.split(", ")]
        return sorted(picked) == sorted((_norm(k), _norm(v)) for k, v in stored)
    if item.ui_type == _ORDER:
        # Another order that also reads well means the learner can be right and marked wrong.
        return _words(reply.get("sentence", "")) == _words(item.correct_answer)
    index = reply.get("index")
    return (
        isinstance(index, int)
        and 0 <= index < len(options)
        and _norm(options[index]) == _norm(item.correct_answer)
    )


async def verify_exercises(
    exercises: list[ExerciseArtifact],
    *,
    level: str,
    lesson_title: str,
    call: Callable[[str], Awaitable[dict]],
    topic: str = "",
) -> tuple[list[ExerciseArtifact], dict]:
    """Returns the surviving exercises and the stats. Raises VerificationUnavailable
    when the pass fails twice: an unchecked key must never be passed off as checked."""
    checked = [exercise for exercise in exercises if is_verifiable(exercise)]
    stats: dict = {
        "method": METHOD,
        "status": "verified",
        "checked": len(checked),
        "agreed": 0,
        "dropped": [],
        "flags": {},
        "exercises": {
            _key(e, i): "unverifiable" for i, e in enumerate(exercises) if not is_verifiable(e)
        },
    }
    if not checked:
        stats["status"] = "none"
        return list(exercises), stats

    replies: dict[int, dict] = {}
    answered = False
    for attempt in range(2):
        # The second try asks only for what the first reply left out.
        missing = {n: item for n, item in enumerate(checked) if n not in replies}
        if not missing:
            break
        try:
            reply = await call(verification_prompt(level, lesson_title, missing, topic))
            answers = reply.get("answers") if isinstance(reply, dict) else None
            if not isinstance(answers, list):
                raise ValueError("no answers list")
            replies |= {
                a["n"]: a for a in answers if isinstance(a, dict) and a.get("n") in missing
            }
            answered = True
        except Exception as exc:
            logger.warning("answer-key verification failed (attempt %d): %s", attempt + 1, exc)
    if not answered:
        raise VerificationUnavailable("blind answer pass failed twice")

    dropped: set[int] = set()
    for n, item in enumerate(checked):
        reply = replies.get(n, {})
        if _agrees(item, reply):
            stats["agreed"] += 1
            stats["exercises"][_key(item, exercises.index(item))] = "verified"
            issues = reply.get("issues") if isinstance(reply.get("issues"), list) else []
            notes = [_ISSUES[issue] for issue in issues if isinstance(issue, str) and issue in _ISSUES]
            if notes:
                stats["flags"][_key(item, exercises.index(item))] = notes
        else:
            dropped.add(id(item))
            stats["dropped"].append(item.id)
            stats["exercises"][_key(item, exercises.index(item))] = "dropped"
    return [exercise for exercise in exercises if id(exercise) not in dropped], stats
