"""News and Book quizzes: the answer key stays on the server.

The quiz is generated once per content fingerprint and cached under its
`quiz_key` with the key and explanations inside. A learner gets
`public_quiz()`, answers through /content-quiz, and only then sees which
option was right. Both generators are templates that used to put the right
option in a fixed slot, so options are shuffled (seeded by the key) before
caching.
"""

from __future__ import annotations

import random
from typing import Any

NEWS_QUIZ_PREFIX = "news:quiz:v4:"
BOOK_QUIZ_PREFIX = "books:quiz:v2:"
QUIZ_ONLY_DETAILS = frozenset({"news_quiz", "chapter_quiz"})
_SECRET_QUESTION_KEYS = ("correct_index", "explanation")


def seal_quiz(quiz: dict[str, Any], quiz_key: str, award: dict[str, Any]) -> dict[str, Any]:
    """Shuffle each question's options and attach what grading needs."""
    rng = random.Random(quiz_key)
    questions = []
    for question in quiz.get("questions", []):
        options = list(question.get("options") or [])
        right = options[int(question.get("correct_index", 0))] if options else None
        rng.shuffle(options)
        questions.append({**question, "options": options,
                          "correct_index": options.index(right) if options else 0})
    return {**quiz, "questions": questions, "quiz_key": quiz_key, "award": award}


def public_quiz(quiz: dict[str, Any]) -> dict[str, Any]:
    """What a learner may see before answering."""
    return {
        **{k: v for k, v in quiz.items() if k != "award"},
        "questions": [
            {k: v for k, v in q.items() if k not in _SECRET_QUESTION_KEYS}
            for q in quiz.get("questions", [])
        ],
    }


def quiz_xp(xp_reward: int, correct: int, total: int) -> int:
    """Same scale the app used: proportional, at least 5 once anything is right."""
    if correct <= 0 or total <= 0:
        return 0
    return max(5, min(xp_reward, round(xp_reward * correct / total)))
