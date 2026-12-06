"""Hash of a lesson's exercises; review approval is bound to it."""
import hashlib
import json
from typing import Any


def exercises_of(content: Any) -> list:
    exercises = content.get("exercises") if isinstance(content, dict) else None
    return exercises if isinstance(exercises, list) else []


def exercises_hash(exercises: Any) -> str:
    canonical = json.dumps(
        exercises if isinstance(exercises, list) else [],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def content_hash(content: Any) -> str:
    return exercises_hash(exercises_of(content))
