"""Text-to-Speech (TTS) service using Piper."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import threading
import wave
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator, Optional

from api.core.config import settings
from api.services.stt.sentence_splitter import split_speakable_fragments

# Absolute path to the ai-service root (2 levels up from api/services/)
_SERVICE_ROOT = Path(__file__).resolve().parent.parent.parent

logger = logging.getLogger(__name__)


class TTSService:
    def __init__(self) -> None:
        self._voice = None
        self._load_lock = threading.Lock()

    def _load_voice(self):
        with self._load_lock:
            return self._load_voice_locked()

    def _load_voice_locked(self):
        if self._voice is not None:
            return self._voice

        try:
            from piper import PiperConfig, PiperVoice  # type: ignore
        except Exception as exc:  # pragma: no cover - runtime dependency
            raise RuntimeError(
                "Piper is not installed. Add 'piper-tts' to requirements."
            ) from exc

        model_path = settings.TTS_MODEL_PATH
        config_path = settings.TTS_CONFIG_PATH

        # Support both absolute model paths and voice IDs like "en_US-lessac-medium".
        # Use _SERVICE_ROOT (absolute) so paths resolve correctly regardless of CWD.
        # The voice and its json ship side by side, so when TTS_CONFIG_PATH is an
        # absolute path its directory is the first place to look. Without this,
        # prod's TTS_MODEL_PATH="en_US-lessac-medium" (a voice id, next to
        # TTS_CONFIG_PATH=/opt/voice-models/piper/...json) reached ONNX Runtime
        # verbatim and every warm-up failed with NO_SUCHFILE.
        config_dir = Path(config_path).parent if config_path else None
        model_candidates = [
            model_path,
            f"{model_path}.onnx",
            *(
                [str(config_dir / model_path), str(config_dir / f"{model_path}.onnx")]
                if config_dir
                else []
            ),
            str(_SERVICE_ROOT / "models" / "piper" / model_path),
            str(_SERVICE_ROOT / "models" / "piper" / f"{model_path}.onnx"),
            os.path.join("models", "piper", model_path),
            os.path.join("models", "piper", f"{model_path}.onnx"),
        ]

        resolved_model_path = next(
            (candidate for candidate in model_candidates if candidate and os.path.exists(candidate)),
            model_path,
        )

        resolved_config_path: Optional[str] = None
        if config_path:
            resolved_config_path = config_path
        else:
            json_candidates = [
                f"{resolved_model_path}.json",
                resolved_model_path.replace(".onnx", ".onnx.json"),
                str(_SERVICE_ROOT / "models" / "piper" / f"{Path(model_path).stem}.onnx.json"),
            ]
            resolved_config_path = next(
                (candidate for candidate in json_candidates if os.path.exists(candidate)),
                None,
            )

        logger.info(f"Loading TTS model: {resolved_model_path}")
        if settings.TTS_INTRA_OP_THREADS > 0:
            import onnxruntime as ort
            from piper.phonemize_espeak import ESPEAK_DATA_DIR

            options = ort.SessionOptions()
            options.intra_op_num_threads = settings.TTS_INTRA_OP_THREADS
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            with open(
                resolved_config_path or f"{resolved_model_path}.json",
                encoding="utf-8",
            ) as config_file:
                voice_config = PiperConfig.from_dict(json.load(config_file))
            self._voice = PiperVoice(
                config=voice_config,
                session=ort.InferenceSession(
                    resolved_model_path,
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                ),
                espeak_data_dir=Path(ESPEAK_DATA_DIR),
                download_dir=Path.cwd(),
            )
        else:
            self._voice = PiperVoice.load(
                resolved_model_path,
                config_path=resolved_config_path,
            )
        return self._voice

    def synthesize(self, text: str) -> bytes:
        voice = self._load_voice()

        # Newer piper-tts versions return AudioChunk iterables.
        chunks = list(voice.synthesize(text))
        if chunks:
            wav_io = io.BytesIO()
            with wave.open(wav_io, "wb") as wav_file:
                wav_file.setnchannels(chunks[0].sample_channels)
                wav_file.setsampwidth(chunks[0].sample_width)
                wav_file.setframerate(chunks[0].sample_rate)
                for chunk in chunks:
                    wav_file.writeframes(chunk.audio_int16_bytes)
            return wav_io.getvalue()

        # Keep compatibility with older piper APIs that write into a buffer.
        wav_io = io.BytesIO()
        try:
            voice.synthesize(text, wav_io, speaker_id=settings.TTS_SPEAKER_ID)
        except TypeError:
            voice.synthesize(text, wav_io)
        return wav_io.getvalue()

    def warmup(self) -> None:
        """Load Piper and run one short inference before readiness."""
        next(self.iter_pcm_chunks("Hi."), None)

    @property
    def sample_rate(self) -> int:
        return int(self._load_voice().config.sample_rate)

    def iter_pcm_chunks(
        self, text: str, *, max_fragment_chars: int = 24, speed: float = 1.0
    ) -> Iterator[bytes]:
        """Yield Piper PCM as soon as the first short fragment is synthesized."""
        voice = self._load_voice()
        extra = ()
        if speed != 1.0:
            from piper import SynthesisConfig

            extra = (SynthesisConfig(length_scale=1.0 / speed),)
        for fragment in split_speakable_fragments(text, max_fragment_chars):
            for chunk in voice.synthesize(fragment, *extra):
                if chunk.audio_int16_bytes:
                    yield chunk.audio_int16_bytes


class SpeechBusyError(RuntimeError):
    """No synthesis slot in time; the caller should retry shortly."""


class SpeechQueue:
    """Synthesis on its own few threads, so a burst cannot take the pool every other route shares.

    Repeated sentences are served from memory. A slot is held until its thread is really done, even after a timeout.
    """

    def __init__(self, workers: int, waiting: int, timeout: float, cache_bytes: int) -> None:
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tts")
        self._capacity = workers + waiting
        self._timeout = timeout
        self._active = 0
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._cache_left = cache_bytes

    def _release(self, _future: object) -> None:
        with self._lock:
            self._active -= 1

    def _remember(self, text: str, audio: bytes) -> None:
        if text in self._cache or len(audio) > 1_000_000:
            return
        self._cache[text] = audio
        self._cache_left -= len(audio)
        while self._cache_left < 0 and self._cache:
            self._cache_left += len(self._cache.popitem(last=False)[1])

    async def synthesize(self, service: TTSService, text: str) -> bytes:
        cached = self._cache.get(text)
        if cached is not None:
            self._cache.move_to_end(text)
            return cached
        with self._lock:
            if self._active >= self._capacity:
                raise SpeechBusyError("speech queue is full")
            self._active += 1
        future = self._executor.submit(service.synthesize, text)
        future.add_done_callback(self._release)
        try:
            audio = await asyncio.wait_for(asyncio.wrap_future(future), timeout=self._timeout)
        except asyncio.TimeoutError as exc:
            raise SpeechBusyError("speech took too long") from exc
        self._remember(text, audio)
        return audio


speech_queue = SpeechQueue(
    workers=max(1, int(os.getenv("TTS_WORKERS", "2"))),
    waiting=max(0, int(os.getenv("TTS_MAX_WAITING", "16"))),
    # Under the 30 s that the app and backend-service wait.
    timeout=float(os.getenv("TTS_TIMEOUT_SECONDS", "25")),
    cache_bytes=16_000_000,
)

_tts_service: Optional[TTSService] = None


def get_tts_service() -> TTSService:
    global _tts_service
    if _tts_service is None:
        _tts_service = TTSService()
    return _tts_service
