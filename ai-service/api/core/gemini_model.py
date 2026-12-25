"""The Gemini model used when Groq cannot answer."""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
# Google shut 1.x and 2.0 down (2.0 on 2026-06-01): a call to one fails, so the fallback would never answer.
_RETIRED_PREFIXES = ("gemini-1.", "gemini-2.0")


def resolve_gemini_model() -> str:
    configured = os.getenv("GEMINI_MODEL", "").strip()
    if not configured:
        return DEFAULT_GEMINI_MODEL
    if configured.startswith(_RETIRED_PREFIXES):
        logger.warning("GEMINI_MODEL=%s is shut down; using %s instead", configured, DEFAULT_GEMINI_MODEL)
        return DEFAULT_GEMINI_MODEL
    return configured
