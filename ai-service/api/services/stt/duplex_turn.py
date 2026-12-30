"""Minimal STT-final → LLM → PCM duplex turn."""

from __future__ import annotations

import asyncio
import logging
import re
import struct
import time
from collections.abc import Awaitable, Callable

from api.services.stt.streaming_tts import (
    StreamingTTS,
    TTSBusyError,
    get_streaming_tts,
)
from api.services.trace_cag.generate import (
    ProviderBusyError,
    _level_guidance,
    stream_llm_tokens,
)

JsonSink = Callable[[dict], Awaitable[None]]
BinarySink = Callable[[bytes], Awaitable[None]]
PersistSink = Callable[[str, str, str], Awaitable[None]]
logger = logging.getLogger(__name__)

_MD_MARKS = re.compile(r"[*`#~]+|(?<!\w)_+|_+(?!\w)")


def _speakable(text: str) -> str:
    """Piper reads markdown marks aloud ("**go**" runs 2.6x longer)."""
    return _MD_MARKS.sub("", text).strip()


# A spoken turn must start answering fast, so it takes less history than a typed one.
_HISTORY_MESSAGES = 6
_HISTORY_CHARS = 2000


def _recent_messages(history: list[dict]) -> list[dict]:
    """The newest earlier messages that fit, in order."""
    kept: list[dict] = []
    room = _HISTORY_CHARS
    for message in reversed(history[-_HISTORY_MESSAGES:]):
        role, content = message.get("role"), str(message.get("content") or "")
        if role not in {"user", "assistant"} or not content:
            continue
        room -= len(content)
        if room < 0:
            break
        kept.insert(0, {"role": role, "content": content})
    return kept


class DuplexTurn:
    def __init__(
        self,
        send_json: JsonSink,
        send_bytes: BinarySink,
        tts: StreamingTTS | None = None,
        persist: PersistSink | None = None,
        system_extra: str = "",
        tts_speed: float = 1.0,
        learner_level: str = "",
        history: list[dict] | None = None,
    ) -> None:
        self._learner_level = learner_level
        self._history = _recent_messages(history or [])
        self._system_extra = system_extra
        self._tts_speed = tts_speed
        self._send_json = send_json
        self._send_bytes = send_bytes
        self._tts = tts or get_streaming_tts()
        self._persist = persist
        self._provider_info: dict = {}

    async def run(
        self,
        final: dict,
        *,
        turn_seq: int,
        tts_enabled: bool = True,
    ) -> bool:
        """False when the turn ended before the learner got any of the reply."""
        session_id = str(final["session_id"])
        turn_id = str(final["turn_id"])
        text = str(final["text"])
        common = {"session_id": session_id, "turn_id": turn_id, "turn_seq": turn_seq}
        from api.services.production_telemetry import record

        started = final.get("_measurement_started_at", time.monotonic())
        self._provider_info = {}
        first_token_ms, first_audio_ms = None, None
        outcome = "error"
        original_json, original_bytes = self._send_json, self._send_bytes

        async def measured_json(payload):
            nonlocal first_token_ms
            await original_json(payload)
            if payload.get("type") == "llm.token" and first_token_ms is None:
                first_token_ms = (time.monotonic() - started) * 1000

        async def measured_bytes(payload):
            nonlocal first_audio_ms
            await original_bytes(payload)
            if first_audio_ms is None:
                first_audio_ms = (time.monotonic() - started) * 1000

        self._send_json, self._send_bytes = measured_json, measured_bytes
        try:
            await self._send_json({"type": "turn_started", **common})
            response = await self._run_pipeline(text, common, tts_enabled)
            await self._send_json({"type": "llm.done", **common})
            if self._persist:
                try:
                    await self._persist(turn_id, text, response)
                    await self._send_json({"type": "turn.persisted", **common})
                except Exception:
                    logger.exception(
                        "Voice persistence failed session=%s turn=%s",
                        session_id,
                        turn_id,
                    )
                    await self._send_json(
                        {
                            "type": "voice.error",
                            "code": "PERSISTENCE_FAILED",
                            "message": "Voice turn could not be saved",
                            **common,
                        }
                    )
                    return True
            await self._send_json(
                {
                    "type": "turn.done",
                    "persistence_status": "persisted" if self._persist else "skipped",
                    **common,
                }
            )
            outcome = "success"
        except asyncio.CancelledError:
            outcome = "cancelled"
            await self._send_json({"type": "turn.cancelled", **common})
            raise
        except ProviderBusyError:
            outcome = "busy"
            await self._send_json(
                {
                    "type": "voice.error",
                    "code": "SERVER_BUSY",
                    "message": "Voice service is busy; retry shortly",
                    "retryable": True,
                    **common,
                }
            )
        except Exception:
            logger.exception("Duplex turn failed session=%s turn=%s", session_id, turn_id)
            await self._send_json(
                {
                    "type": "voice.error",
                    "code": "TURN_FAILED",
                    "message": "Voice turn failed",
                    **common,
                }
            )
        finally:
            self._send_json, self._send_bytes = original_json, original_bytes
            usage = self._provider_info.get("usage") or {}
            record("production_voice_metrics", {
                "event_type": "voice_turn", "outcome": outcome,
                "latency_ms": (time.monotonic() - started) * 1000,
                "ttft_ms": first_token_ms, "first_audio_ms": first_audio_ms,
                "tts_enabled": tts_enabled,
                "provider": self._provider_info.get("provider"),
                "model": self._provider_info.get("model"),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "cached_tokens": usage.get("cached_tokens"),
                "usage_source": usage.get("source", "missing"),
                "server_scope": "stt_final_dequeued_to_pcm_send",
            })
        return outcome == "success" or first_token_ms is not None

    async def _run_pipeline(
        self, text: str, common: dict, tts_enabled: bool
    ) -> str:
        fragments: asyncio.Queue[tuple[int, str] | None] = asyncio.Queue(
            maxsize=2 if tts_enabled else 0
        )
        try:
            async with asyncio.TaskGroup() as tasks:
                producer = tasks.create_task(
                    self._produce_fragments(text, common, fragments)
                )
                if tts_enabled:
                    tasks.create_task(self._consume_fragments(fragments, common))
        except* ProviderBusyError as errors:
            raise ProviderBusyError("Voice provider capacity exhausted") from errors
        return producer.result()

    async def _produce_fragments(
        self,
        text: str,
        common: dict,
        fragments: asyncio.Queue[tuple[int, str] | None],
    ) -> str:
        buffer = ""
        response = ""
        sanitizer = _ThinkSanitizer()
        sentence_seq = 0
        async for raw_token in stream_llm_tokens(
            system_prompt=(
                "You are Lexi, a concise English tutor. Reply naturally in 1-2 "
                "short sentences and do not reveal internal reasoning. Answer what "
                "the learner asked before correcting anything."
                + (f"\n{_level_guidance(self._learner_level)}" if self._learner_level else "")
                + (f"\n{self._system_extra}" if self._system_extra else "")
            ),
            messages=[*self._history, {"role": "user", "content": text}],
            user_input=text,
            max_tokens=96,
            allow_gemini_fallback=False,
            provider_info=self._provider_info,
        ):
            token = sanitizer.feed(raw_token)
            if not token:
                continue
            response += token
            await self._send_json({"type": "llm.token", "text": token, **common})
            buffer += token
            fragment, buffer = _take_fragment(buffer)
            if fragment:
                sentence_seq += 1
                await self._emit_fragment(sentence_seq, fragment, common, fragments)
        buffer += sanitizer.finish()
        if buffer.strip():
            sentence_seq += 1
            await self._emit_fragment(sentence_seq, buffer.strip(), common, fragments)
        await fragments.put(None)
        return response.strip()

    async def _emit_fragment(
        self,
        sentence_seq: int,
        fragment: str,
        common: dict,
        fragments: asyncio.Queue[tuple[int, str] | None],
    ) -> None:
        await self._send_json(
            {
                "type": "sentence.final",
                "sentence_seq": sentence_seq,
                "text": fragment,
                **common,
            }
        )
        await fragments.put((sentence_seq, fragment))

    async def _consume_fragments(
        self,
        fragments: asyncio.Queue[tuple[int, str] | None],
        common: dict,
    ) -> None:
        audio_seq = 0
        silent = False
        while (fragment := await fragments.get()) is not None:
            if silent:
                continue
            sentence_seq, text = fragment
            try:
                audio_seq = await self._speak(sentence_seq, text, audio_seq, common)
            except TTSBusyError:
                # Someone else is being spoken to: this reply is read, not heard.
                silent = True
                await self._send_json(
                    {"type": "tts.audio.end", "sentence_seq": sentence_seq, **common}
                )

    async def _speak(
        self,
        sentence_seq: int,
        text: str,
        audio_seq: int,
        common: dict,
    ) -> int:
        text = _speakable(text)
        if not text:
            return audio_seq
        await self._send_json(
            {
                "type": "tts.audio.start",
                "sentence_seq": sentence_seq,
                "sample_rate": self._tts.sample_rate,
                "channels": 1,
                "format": "pcm16le",
                **common,
            }
        )
        speed = {"speed": self._tts_speed} if self._tts_speed != 1.0 else {}
        async for pcm in self._tts.stream(text, **speed):
            for offset in range(0, len(pcm), 4096):
                payload = pcm[offset : offset + 4096]
                header = struct.pack(
                    ">BBIHII",
                    1,
                    2,
                    common["turn_seq"],
                    sentence_seq,
                    audio_seq,
                    len(payload),
                )
                await self._send_bytes(header + payload)
                audio_seq += 1
        await self._send_json(
            {"type": "tts.audio.end", "sentence_seq": sentence_seq, **common}
        )
        return audio_seq


def _take_fragment(buffer: str, max_chars: int = 48) -> tuple[str | None, str]:
    for index, char in enumerate(buffer):
        if char in ".!?" and (index + 1 == len(buffer) or buffer[index + 1].isspace()):
            return buffer[: index + 1].strip(), buffer[index + 1 :].lstrip()
    if len(buffer) < max_chars:
        return None, buffer
    cut = buffer.rfind(" ", 0, max_chars + 1)
    cut = cut if cut >= 8 else max_chars
    return buffer[:cut].strip(), buffer[cut:].lstrip()


class _ThinkSanitizer:
    _start = "<think>"
    _end = "</think>"

    def __init__(self) -> None:
        self._buffer = ""
        self._hidden = False

    def feed(self, token: str) -> str:
        self._buffer += token
        output = ""
        while self._buffer:
            marker = self._end if self._hidden else self._start
            index = self._buffer.find(marker)
            if index >= 0:
                if not self._hidden:
                    output += self._buffer[:index]
                self._buffer = self._buffer[index + len(marker) :]
                self._hidden = not self._hidden
                continue
            keep = _marker_prefix_length(self._buffer, marker)
            if not self._hidden:
                output += self._buffer[:-keep] if keep else self._buffer
            self._buffer = self._buffer[-keep:] if keep else ""
            break
        return output

    def finish(self) -> str:
        if self._hidden or self._buffer in {
            self._start[:index] for index in range(1, len(self._start))
        }:
            self._buffer = ""
            return ""
        output, self._buffer = self._buffer, ""
        return output


def _marker_prefix_length(value: str, marker: str) -> int:
    return max(
        (
            size
            for size in range(1, min(len(value), len(marker) - 1) + 1)
            if value.endswith(marker[:size])
        ),
        default=0,
    )
