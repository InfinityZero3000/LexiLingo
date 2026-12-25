"""Embedding service for V3 retrieval.

Uses Sentence-Transformers to encode text into embeddings.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

from api.core.config import settings
from api.services.gemini_compat import import_generativeai

logger = logging.getLogger(__name__)

# Share loaded SentenceTransformer instances across callers (e.g. RetrievalServiceV3
# and DocumentIntelligenceService) so the same weights are not loaded multiple times.
_SHARED_MODELS: Dict[Tuple[str, str], Any] = {}
_SHARED_MODELS_LOCK = threading.Lock()
_GEMINI_MODEL = "models/text-embedding-004"
_DISK_CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cache"


def get_shared_sentence_transformer(model_name: str, device: str) -> Any:
    """The one SentenceTransformer per (model, device) in this process."""
    from sentence_transformers import (
        SentenceTransformer,
    )  # lazy import: not available on all platforms

    with _SHARED_MODELS_LOCK:
        model = _SHARED_MODELS.get((model_name, device))
        if model is None:
            logger.info(f"Loading embedding model: {model_name} on {device}")
            model = SentenceTransformer(model_name, device=device)
            _SHARED_MODELS[(model_name, device)] = model
        return model


class EmbeddingServiceV3:
    def __init__(self) -> None:
        self._model = None
        self._fallback_mode = False
        self._fallback_reason: str | None = None
        self._fallback_dim = 384
        self._model_name = getattr(
            settings, "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        )
        self._device = getattr(settings, "EMBEDDING_DEVICE", "cpu")

    def _should_force_fallback(self) -> tuple[bool, str | None]:
        if os.getenv("V3_FORCE_HASH_EMBEDDINGS", "").strip() in {"1", "true", "yes"}:
            return True, "forced by V3_FORCE_HASH_EMBEDDINGS"

        try:
            numpy_version = importlib.metadata.version("numpy")
            torch_version = importlib.metadata.version("torch")
        except importlib.metadata.PackageNotFoundError:
            return False, None
        except Exception:
            return False, None

        def _major_minor(version: str) -> tuple[int, int]:
            parts = re.findall(r"\d+", version)
            if not parts:
                return (0, 0)
            major = int(parts[0])
            minor = int(parts[1]) if len(parts) > 1 else 0
            return (major, minor)

        np_major, _ = _major_minor(numpy_version)
        torch_major, torch_minor = _major_minor(torch_version)
        if np_major >= 2 and torch_major == 2 and torch_minor < 4:
            return (
                True,
                f"incompatible torch/numpy combo detected (torch={torch_version}, numpy={numpy_version})",
            )

        return False, None

    def _load_model(self) -> Any:
        if self._model is None and not self._fallback_mode:
            force_fallback, reason = self._should_force_fallback()
            if force_fallback:
                self._fallback_mode = True
                self._fallback_reason = reason
                logger.warning(
                    "Embedding model disabled (%s). Using deterministic hash embeddings.",
                    reason,
                )
                return None
            try:
                self._model = get_shared_sentence_transformer(
                    self._model_name, self._device
                )
            except Exception as exc:  # pragma: no cover - environment-dependent
                self._fallback_mode = True
                self._fallback_reason = str(exc)
                logger.warning(
                    "Embedding model unavailable (%s). Falling back to deterministic hash embeddings.",
                    exc,
                )
        return self._model

    def embed_texts(self, texts: List[str], *, allow_cloud: bool = True) -> np.ndarray:
        return self.encode_batch(texts, allow_cloud=allow_cloud)[1]

    def encode_batch(
        self, texts: List[str], *, allow_cloud: bool = True, cache: bool = False
    ) -> tuple[str, np.ndarray]:
        """Return the actual encoder with the batch, never shared last-call state."""
        if not texts:
            return "hash-v1", np.empty((0, self._fallback_dim), dtype=np.float32)

        # Opt-in: a Gemini key is set as the chat fallback, and must not move retrieval to another vector space.
        prefer_cloud = os.getenv("TRACECAG_CLOUD_EMBEDDINGS", "false").lower() in {
            "1",
            "true",
            "yes",
        }
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if allow_cloud and prefer_cloud and gemini_key:
            try:
                genai = import_generativeai()
                genai.configure(api_key=gemini_key)

                # embed_content takes `content` (singular) per call.
                # Batch by calling once per text then stacking.
                rows: list[list[float]] = []
                for text in texts:
                    response = genai.embed_content(
                        model=_GEMINI_MODEL,
                        content=text,
                    )
                    emb = (
                        response.get("embedding")
                        if isinstance(response, dict)
                        else getattr(response, "embedding", None)
                    )
                    if not emb or not isinstance(emb, list):
                        raise ValueError(
                            f"Unexpected Gemini embedding response: {response!r}"
                        )
                    rows.append(emb)

                arr = np.array(rows, dtype=np.float32)
                norms = np.linalg.norm(arr, axis=1, keepdims=True)
                norms[norms == 0] = 1.0
                logger.info(f"Generated {len(texts)} embeddings via Gemini API")
                return f"gemini:{_GEMINI_MODEL}", arr / norms
            except Exception as e:
                logger.warning(
                    f"Failed to generate embeddings via Gemini API: {e}. Falling back to local model."
                )

        model = self._load_model()
        if model is None:
            return "hash-v1", self._embed_texts_fallback(texts)
        return f"sentence-transformers:{self._model_name}", self._encode_local(model, texts, cache=cache)

    def _encode_local(self, model: Any, texts: List[str], *, cache: bool = False) -> np.ndarray:
        """A catalogue batch is read back from disk, so a restart does not re-encode the whole graph.

        Only one file is kept, so `cache` is for the concept catalogue alone.
        """
        if not cache:
            return np.asarray(model.encode(texts, normalize_embeddings=True))
        # ponytail: keyed by model name and texts; new weights under the same name need the file deleted.
        key = hashlib.sha256("\0".join([self._model_name, *texts]).encode("utf-8")).hexdigest()
        path = _DISK_CACHE_DIR / f"embeddings-{key}.npy"
        try:
            vectors = np.load(path)
            if len(vectors) == len(texts):
                return vectors
        except (OSError, ValueError):
            pass
        vectors = np.asarray(model.encode(texts, normalize_embeddings=True), dtype=np.float32)
        try:
            _DISK_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".partial")
            with partial.open("wb") as handle:
                np.save(handle, vectors)
            partial.replace(path)
            for old in _DISK_CACHE_DIR.glob("embeddings-*.npy"):
                if old != path:
                    old.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not cache embeddings: %s", exc)
        return vectors

    def embed_text(self, text: str, *, allow_cloud: bool = True) -> np.ndarray:
        return self.embed_texts([text], allow_cloud=allow_cloud)[0]

    def _embed_texts_fallback(self, texts: List[str]) -> np.ndarray:
        """Generate lightweight deterministic embeddings without external ML deps."""
        vectors = [self._embed_one_fallback(text) for text in texts]
        return np.asarray(vectors, dtype=np.float32)

    def _embed_one_fallback(self, text: str) -> np.ndarray:
        vec = np.zeros(self._fallback_dim, dtype=np.float32)
        tokens = re.findall(r"\w+", (text or "").lower())
        if not tokens:
            return vec

        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            # Use 4 bytes to choose index and one byte for sign/magnitude.
            idx = int.from_bytes(digest[:4], "big") % self._fallback_dim
            sign = -1.0 if (digest[4] & 1) else 1.0
            weight = 0.5 + (digest[5] / 255.0)
            vec[idx] += sign * weight

        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec
