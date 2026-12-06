"""Hashes of lesson content; review approval is bound to `content_hash`."""
import hashlib
import json
from typing import Any

# Keys of `Lesson.content` the server owns: evidence about how the lesson was made,
# not something a learner sees. A client copy is replaced by the stored one.
SERVER_KEYS = (
    "provenance",
    "generated_by",
    "generation_mode",
    "verification",
    "model",
    "generated_at",
    "source_job_id",
    "prompt_version",
)


def exercises_of(content: Any) -> list:
    exercises = content.get("exercises") if isinstance(content, dict) else None
    return exercises if isinstance(exercises, list) else []


def _digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def exercises_hash(exercises: Any) -> str:
    return _digest(exercises if isinstance(exercises, list) else [])


def content_hash(content: Any) -> str:
    """Everything a learner can see in the lesson (content minus the evidence keys)."""
    visible = {k: v for k, v in content.items() if k not in SERVER_KEYS} if isinstance(content, dict) else {}
    return _digest(visible)
