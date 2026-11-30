"""Shows a Lexi reply while it is still being generated.

The reply the learner keeps is always `sanitize_lexi_response(whole text)`: the
`done` event carries it and nothing here can change it. What this module adds is
a preview. It releases the sanitized text of a prefix of the stream, and only a
prefix that the whole-text cleanup cannot rewrite later:

- it ends at a space, so no word and no marker (`concept:x`, `[JIT_SOFT_GRAPH]`,
  `**`, a fence) is cut in two;
- it holds no open `<think>`, no open ``` fence and no open `**` pair, because
  the cleanup removes the first and the client renders the other two as blocks;
- it does not end on a token holding Arabic script, which the greeting rule
  removes only once it sees the comma after it.

Three things make the stream give up instead: an internal-context leak, a graph
payload marker, or a prefix that turns out not to start the final text. It then
sends nothing more until the end, and `done` repairs the screen as it did before.
"""

from __future__ import annotations

import logging
import re

from api.services.lexi_pipeline_helpers import (
    CONCEPT_LEAK,
    LOST_WORDS_RESPONSE,
    _INTERNAL_CONTEXT_FALLBACK,
    sanitize_lexi_response,
)

logger = logging.getLogger(__name__)

MIN_STEP_CHARS = 16

_GRAPH_JSON_START = re.compile(r'^\s*\{\\?"v', flags=re.IGNORECASE | re.MULTILINE)
_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_NOT_A_REPLY = (LOST_WORDS_RESPONSE, _INTERNAL_CONTEXT_FALLBACK)


def chunk_texts(text: str, continuing: bool) -> list[str]:
    """The word-by-word shape the client has always received."""
    if continuing and text.startswith(" "):
        text = text[1:]
    return [word + " " for word in text.split(" ")] if text else []


class ReplyStreamer:
    def __init__(self, expected_language: str | None = None) -> None:
        self._language = expected_language
        self._raw = ""
        self._cut = -1
        self._sent = ""
        self._gave_up = False

    def feed(self, token: str) -> list[str]:
        self._raw += token
        if self._gave_up or self._raw.rfind(" ", 0, len(self._raw) - 1) <= self._cut:
            return []
        cut = self._safe_cut()
        if cut is None:
            return []
        clean = self._clean(self._raw[:cut])
        if clean is None:
            self._cut = cut
            return []
        if not clean.startswith(self._sent):
            logger.debug("Lexi stream preview diverged from the cleaned reply; holding the rest")
            self._gave_up = True
            return []
        if self._sent and len(clean) - len(self._sent) < MIN_STEP_CHARS:
            return []
        chunks = chunk_texts(clean[len(self._sent):], bool(self._sent))
        self._sent, self._cut = clean, cut
        return chunks

    def finish(self) -> tuple[str, list[str]]:
        """The reply to keep, and whatever of it the preview has not sent."""
        raw = self._raw.strip()
        reply = sanitize_lexi_response(raw, expected_language=self._language) if raw else ""
        if not reply or not reply.startswith(self._sent):
            return reply, []
        return reply, chunk_texts(reply[len(self._sent):], bool(self._sent))

    def _clean(self, prefix: str) -> str | None:
        if not prefix.strip():
            return None
        clean = sanitize_lexi_response(prefix, expected_language=self._language)
        return None if clean in _NOT_A_REPLY else clean

    def _safe_cut(self) -> int | None:
        raw = self._raw
        lowered = raw.lower()
        if CONCEPT_LEAK.search(raw) or "[jit_soft_graph]" in lowered or _GRAPH_JSON_START.search(raw):
            self._gave_up = True
            return None
        cut = raw.rfind(" ", 0, len(raw) - 1)
        while cut > self._cut:
            if self._complete_before(raw, lowered, cut):
                return cut
            cut = raw.rfind(" ", 0, cut)
        return None

    @staticmethod
    def _complete_before(raw: str, lowered: str, cut: int) -> bool:
        if raw.count("```", 0, cut) % 2 or raw.count("**", 0, cut) % 2:
            return False
        opened = lowered.rfind("<think", 0, cut)
        if opened != -1 and opened > lowered.rfind("</think>", 0, cut):
            return False
        last_word = raw[:cut].rsplit(None, 1)[-1:]
        return not (last_word and _ARABIC.search(last_word[0]))
