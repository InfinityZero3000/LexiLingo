"""Review state of AI-drafted `question_bank` rows.

A row a person wrote has no `review_state` and no AI provenance; it behaves as
it always did. A row a model drafted, or one imported from a CSV file (which can
carry model output), lands `needs_review` and inactive, and is
servable (to the level exam) only while `approved` at the hash of the content it
was approved at, so a direct edit in the database withdraws approval too.
Pure functions; the admin route does the I/O.
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from app.core.content_hash import digest

NEEDS_REVIEW = "needs_review"
APPROVED = "approved"
REJECTED = "rejected"
REVIEW_STATES = (NEEDS_REVIEW, APPROVED, REJECTED)
REJECT_REASON_MIN_CHARS = 20


def content_hash(prompt: Any, options: Any, answer: Any, explanation: Any, difficulty_level: Any) -> str:
    return digest(
        {
            "prompt": prompt,
            "options": options,
            "answer": answer,
            "explanation": explanation,
            "difficulty_level": difficulty_level,
        }
    )


def question_hash(question: Any) -> str:
    """What a learner sees and is graded on, as one hash (ORM row or mapping)."""

    def field(name: str) -> Any:
        return question.get(name) if isinstance(question, dict) else getattr(question, name, None)

    return content_hash(
        field("prompt"), field("options"), field("answer"), field("explanation"), field("difficulty_level")
    )


def is_ai(question: Any) -> bool:
    provenance = getattr(question, "provenance", None)
    origin = provenance.get("origin") if isinstance(provenance, dict) else None
    # A review state with no provenance is a corrupt AI row, not a human one.
    return getattr(question, "review_state", None) is not None or str(origin or "").startswith("ai")


def reviewed_hash(question: Any) -> str | None:
    provenance = getattr(question, "provenance", None)
    review = provenance.get("review") if isinstance(provenance, dict) else None
    value = review.get("hash") if isinstance(review, dict) else None
    return value if isinstance(value, str) else None


def is_servable(question: Any) -> bool:
    """May the level exam draw this row?"""
    if not is_ai(question):
        return True
    return (
        getattr(question, "review_state", None) == APPROVED
        and reviewed_hash(question) == question_hash(question)
    )


def activation_allowed(question: Any, merged: dict[str, Any]) -> bool:
    """May `is_active=True` be set on `question` once `merged` (field -> new value) is applied?"""
    if not is_ai(question):
        return True
    fields = ("prompt", "options", "answer", "explanation", "difficulty_level")
    after = content_hash(*(merged.get(name, getattr(question, name, None)) for name in fields))
    return question.review_state == APPROVED and reviewed_hash(question) == after


def withdraw_if_edited(question: Any) -> bool:
    """After an edit: an AI row whose content no longer matches its review goes back
    to `needs_review` and inactive. True when it did."""
    if not is_ai(question) or question.review_state is None:
        return False
    stamped = reviewed_hash(question)
    if stamped is None or stamped == question_hash(question):
        return False
    provenance = copy.deepcopy(question.provenance or {})
    provenance.pop("review", None)
    provenance["edited"] = True
    question.provenance = provenance
    question.review_state = NEEDS_REVIEW
    question.is_active = False
    return True


def apply_review(
    question: Any,
    *,
    decision: str,
    reviewer_id: str,
    reason: str | None,
    now: datetime,
    warnings: list[str] | None = None,
) -> None:
    """Record a decision on the row. The caller has already checked lint for an approval."""
    provenance = copy.deepcopy(question.provenance or {})
    review: dict[str, Any] = {
        "decision": decision,
        "by": reviewer_id,
        "at": now.isoformat(),
        "hash": question_hash(question),
        "reason": reason,
    }
    if decision == "approve":
        review["lint_warnings"] = list(warnings or [])
        question.review_state = APPROVED
        question.is_active = True
    else:
        question.review_state = REJECTED
        question.is_active = False
    provenance["review"] = review
    question.provenance = provenance
