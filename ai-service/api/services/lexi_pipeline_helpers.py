"""Pure helpers for the Lexi chat pipeline (TTS, STT, response sanitization)."""

import asyncio
import base64
import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

from api.services.internal_payloads import strip_jit_graph_blocks

logger = logging.getLogger(__name__)

_GTTS_REQUEST_TIMEOUT_S = 5.0
# Its own small pool: a slow Google must not hold the default threads that KG lookups use.
_GTTS_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gtts")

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

    tts = gTTS(text=clean_text, lang='en', slow=False, timeout=_GTTS_REQUEST_TIMEOUT_S)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')


_RICH_FENCE_RE = re.compile(
    r"```(chart|callout|vocab|fix|steps|grammar|compare)[ \t]*(?:\r?\n|\Z)(.*?)(```|\Z)",
    flags=re.DOTALL | re.IGNORECASE,
)
_SPOKEN_FIELDS = {
    "fix": {"right", "why"},
    "grammar": {"title", "use", "right", "example", "tip"},
    "vocab": {"word", "meaning", "example"},
    "compare": {"left", "right", "tip"},
}


def _spoken_card_lines(kind: str, body: str):
    if kind == "chart" or body.startswith(("{", "[")):
        return
    for index, raw in enumerate(body.splitlines()):
        line = raw.strip()
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if kind == "grammar":
            key = key.rstrip("0123456789")
        if kind in _SPOKEN_FIELDS:
            if not sep or key not in _SPOKEN_FIELDS[kind]:
                continue
            line = value.strip()
        elif kind == "callout" and index == 0:
            line = re.sub(r"^(tip|warning|note|example)\b[:：]?\s*", "", line, flags=re.I)
        if sep and key in {"wrong", "ipa", "pos", "formula", "formula2"}:
            continue
        if line:
            yield line.replace("|", " ")


def strip_rich_fences_for_tts(text: str) -> str:
    """Prefer prose. Only speak safe fields of complete cards as a fallback."""
    without_fences = _RICH_FENCE_RE.sub(" ", text)
    lines = [
        line.replace("|", " ")
        for line in without_fences.splitlines()
        if not re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", line)
    ]
    prose = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if prose:
        return prose

    parts = [
        line
        for kind, body, closing in _RICH_FENCE_RE.findall(text)
        if closing
        for line in _spoken_card_lines(kind.lower(), body.strip())
    ]
    return re.sub(r"\s+", " ", ". ".join(parts)).strip()


async def synthesize_tts(text: str) -> Optional[str]:
    """Generate TTS audio and return base64-encoded MP3."""
    try:
        spoken = strip_rich_fences_for_tts(text)
        clean = re.sub(r'[*_~`#]', '', spoken)
        clean = re.sub(r'[\U00010000-\U0010ffff]', '', clean, flags=re.UNICODE)
        clean = clean.strip()
        if not clean:
            return None

        audio_b64 = await asyncio.get_running_loop().run_in_executor(
            _GTTS_POOL, _generate_gtts_b64, clean
        )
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
