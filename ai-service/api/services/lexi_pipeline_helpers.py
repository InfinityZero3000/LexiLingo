"""Pure helpers for the Lexi chat pipeline (TTS, STT, response sanitization)."""

import asyncio
import base64
import io
import logging
import re
from typing import List, Optional

from api.services.internal_payloads import strip_jit_graph_blocks

logger = logging.getLogger(__name__)

_INTERNAL_CONTEXT_FALLBACK = (
    "Squawk! I couldn't form a safe reply just now. Please try again."
)

LOST_WORDS_RESPONSE = "Squawk! I lost my words for a second. Could you ask that again?"
CONCEPT_LEAK = re.compile(r"\bconcept:[a-z0-9_.:-]+", flags=re.IGNORECASE)

_GREETING_NAME_GLITCH = re.compile(
    r"(?P<greeting>\b(?:chào\s+bạn|hello|hi|hey)[.!?]?\s+)"
    r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]+(?=\s*[,،])",
    flags=re.IGNORECASE,
)


def _remove_unexpected_script(
    text: str,
    expected_language: str | None,
) -> str:
    language = (
        str(expected_language or "")
        .lower()
        .replace("_", "-")
        .split("-", 1)[0]
    )
    if language not in {"en", "vi", "es", "fr"}:
        return text
    cleaned = _GREETING_NAME_GLITCH.sub(r"\g<greeting>", text)
    cleaned = re.sub(r"([.!?])\s*,\s*", r"\1 ", cleaned)
    cleaned = re.sub(r"\s+([,.;!?])", r"\1", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned)


def _normalize_markdown_for_lexi(text: str) -> str:
    """Normalize malformed markdown emphasis markers produced by model output."""
    if "**" not in text:
        return text

    out: List[str] = []
    in_bold = False
    open_idx: Optional[int] = None
    i = 0
    n = len(text)

    while i < n:
        is_double_star = text[i:i + 2] == "**"
        is_exact_pair = (
            is_double_star
            and (i == 0 or text[i - 1] != "*")
            and (i + 2 >= n or text[i + 2] != "*")
        )

        if not is_exact_pair:
            out.append(text[i])
            i += 1
            continue

        prev_ch = text[i - 1] if i > 0 else ""
        next_ch = text[i + 2] if i + 2 < n else ""
        can_open = bool(next_ch) and not next_ch.isspace()
        can_close = bool(prev_ch) and not prev_ch.isspace()

        if not in_bold:
            if can_open:
                open_idx = len(out)
                out.append("**")
                in_bold = True
        else:
            if can_close:
                out.append("**")
                in_bold = False
                open_idx = None

        i += 2

    if in_bold and open_idx is not None:
        out.pop(open_idx)

    return "".join(out)


def sanitize_lexi_response(
    text: str,
    expected_language: str | None = None,
) -> str:
    """Remove internal TraceCAG debug payloads from user-facing Lexi output."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return LOST_WORDS_RESPONSE

    cleaned = re.sub(r"<think\b[^>]*>[\s\S]*?</think>", "", cleaned, flags=re.IGNORECASE)
    # An unpaired closing tag, with no opening tag to match. Qwen3 answers a
    # "/no_think" prompt by emitting an empty reasoning block, and only the
    # closing tag survives — measured on lexilingo-qwen3-1.7b, the model
    # OLLAMA_MODEL names as the fallback provider. The paired pattern above
    # cannot see it, so Lexi opened her reply with "</think>" whenever Groq was
    # down and the local model answered.
    cleaned = re.sub(r"^\s*</think>\s*", "", cleaned, flags=re.IGNORECASE)

    if CONCEPT_LEAK.search(cleaned):
        return _INTERNAL_CONTEXT_FALLBACK

    cleaned = strip_jit_graph_blocks(cleaned)

    cleaned = re.sub(
        r"^\s*\{(?:\\?\"v\\?\"|\"v\")[\s\S]*?(?:\\?\"e\\?\"|\"e\")[\s\S]*?\}\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE | re.MULTILINE,
    )

    cleaned = cleaned.replace("\\*", "*")
    cleaned = cleaned.replace("\\_", "_")

    cleaned = _remove_unexpected_script(cleaned, expected_language)

    cleaned = _normalize_markdown_for_lexi(cleaned)

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if not cleaned:
        return LOST_WORDS_RESPONSE

    return cleaned


def _generate_gtts_b64(clean_text: str) -> str:
    from gtts import gTTS

    tts = gTTS(text=clean_text, lang='en', slow=False)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')


_RICH_FENCE_RE = re.compile(
    r"```(?:chart|callout|vocab|fix|steps|grammar|compare)[ \t]*\n(.*?)```",
    flags=re.DOTALL | re.IGNORECASE,
)


def strip_rich_fences_for_tts(text: str) -> str:
    """Remove structured visual card blocks so TTS only speaks natural prose."""
    without_fences = _RICH_FENCE_RE.sub(" ", text)
    # Also drop markdown table separator lines and pipes if a table is present.
    lines = [
        line.replace("|", " ")
        for line in without_fences.splitlines()
        if not re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", line)
    ]
    prose = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if prose:
        return prose

    # Fallback when a reply consisted solely of a structured block: keep values
    # of human-readable lines without field prefixes or JSON.
    fallback_parts: List[str] = []
    for match in _RICH_FENCE_RE.finditer(text):
        body = match.group(1).strip()
        if body.startswith("{"):
            continue
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if ":" in line:
                key, val = line.split(":", 1)
                if key.strip().lower() in {"ipa", "pos"}:
                    continue
                line = val.strip()
            line = re.sub(r"[\[\]|]", " ", line)
            if line:
                fallback_parts.append(line)
    return re.sub(r"\s+", " ", ". ".join(fallback_parts)).strip()


async def synthesize_tts(text: str) -> Optional[str]:
    """Generate TTS audio and return base64-encoded MP3."""
    try:
        spoken = strip_rich_fences_for_tts(text)
        clean = re.sub(r'[*_~`#]', '', spoken)
        clean = re.sub(r'[\U00010000-\U0010ffff]', '', clean, flags=re.UNICODE)
        clean = clean.strip()
        if not clean:
            return None

        audio_b64 = await asyncio.to_thread(_generate_gtts_b64, clean)
        logger.info(f" Lexi TTS: {len(audio_b64)} bytes base64")
        return audio_b64
    except Exception as e:
        logger.warning(f"TTS failed: {e}")
        return None


async def transcribe_audio(audio_base64: str) -> Optional[str]:
    """Compatibility path for short clips while clients migrate to WebSocket STT."""
    try:
        from api.services.handlers.whisper_handler import get_whisper_handler

        audio_bytes = base64.b64decode(audio_base64, validate=True)
        result = await get_whisper_handler().transcribe(audio=audio_bytes, language="en")
        text = result.get("text", "")
        logger.info(" Lexi STT: %d chars", len(text))
        return text if text else None
    except Exception as e:
        logger.warning(f"STT failed: {e}")
        return None
