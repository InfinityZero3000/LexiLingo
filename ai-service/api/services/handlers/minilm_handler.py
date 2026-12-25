"""
MiniLM Handler - Sentence Embeddings for Semantic Search

Manages sentence-transformers/all-MiniLM-L6-v2 for:
- Embedding user queries
- Semantic similarity search against KG concept descriptions
- Retrieval augmentation in the TraceCAG pipeline
"""

import asyncio
import json
import logging
import os
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

import numpy as np

logger = logging.getLogger(__name__)

# Candidate texts (catalog entries, KG concepts) repeat across requests while the
# query never does, so only candidate vectors are kept. 4096 x 384 floats ~ 6 MB.
# Module level: the gateway builds a new handler on every reload.
_VECTOR_CACHE_MAX = 4096
# The model reads 256 tokens at most, so a longer text gains nothing from being a key; one stray
# 100 KB description x 4096 slots would. Such texts are encoded each time and never stored.
_VECTOR_KEY_MAX_CHARS = 2000
_vector_cache: "OrderedDict[tuple, np.ndarray]" = OrderedDict()


_VECTOR_FILE_VERSION = 1


def gateway_model_id() -> str:
    """The model id the gateway's `minilm` registers with (see gateway_setup._register_minilm)."""
    return os.getenv("MINILM_MODEL_ID", "sentence-transformers/all-MiniLM-L6-v2")


def _model_tag(model_id: str) -> str:
    # A local MINILM_MODEL_PATH loads other weights under the same id, so it is part of the tag.
    return f"{model_id}@{os.getenv('MINILM_MODEL_PATH') or ''}"


def save_vector_cache(path: str, model_id: str) -> int:
    """Write the real-model candidate vectors to `path` (atomic); returns how many were written.

    After a restart every catalog text missed and the first /recommendations paid ~1.5 s of
    encoding. The file lets the next process start with the vectors this one already made.
    An empty cache never overwrites a file: a process that served nothing has nothing better.
    """
    space = (model_id, False)
    items = [(k[1], v) for k, v in list(_vector_cache.items()) if k[0] == space]
    if not items:
        return 0
    texts = [t for t, _ in items]
    vectors = np.stack([v for _, v in items]).astype(np.float32)
    meta = json.dumps(
        {"version": _VECTOR_FILE_VERSION, "model": _model_tag(model_id), "texts": texts}
    ).encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "wb") as fh:
        np.savez(fh, vectors=vectors, meta=np.frombuffer(meta, dtype=np.uint8))
    os.replace(tmp, path)
    return len(texts)


def load_vector_cache(path: str, model_id: str) -> int:
    """Fill the candidate-vector cache from `path`; returns how many vectors were loaded.

    A missing, foreign (other model) or malformed file loads nothing: the cache simply fills
    from requests as before. Never unpickles.
    """
    if not os.path.exists(path):
        return 0
    with np.load(path, allow_pickle=False) as data:
        meta = json.loads(bytes(data["meta"]).decode("utf-8"))
        vectors = np.asarray(data["vectors"], dtype=np.float32)
    texts = meta.get("texts") or []
    if (
        meta.get("version") != _VECTOR_FILE_VERSION
        or meta.get("model") != _model_tag(model_id)
        or vectors.ndim != 2
        or vectors.shape != (len(texts), MiniLMHandler.EMBEDDING_DIM)
        or not np.isfinite(vectors).all()
    ):
        logger.warning("MiniLM vector file %s does not match this model; ignored", path)
        return 0
    space = (model_id, False)
    loaded = 0
    for text, vec in zip(texts[-_VECTOR_CACHE_MAX:], vectors[-_VECTOR_CACHE_MAX:]):
        if not isinstance(text, str) or len(text) > _VECTOR_KEY_MAX_CHARS:
            continue
        # setdefault: a vector a request already computed in this process wins over the file
        _vector_cache.setdefault((space, text), np.array(vec, dtype=np.float32))
        loaded += 1
    while len(_vector_cache) > _VECTOR_CACHE_MAX:
        _vector_cache.popitem(last=False)
    return loaded


async def warm_vector_cache(path: str) -> int:
    """Startup warm-up: read the saved candidate vectors off the event loop."""
    loaded = await asyncio.to_thread(load_vector_cache, path, gateway_model_id())
    logger.info("MiniLM candidate vectors warmed from %s: %d", path, loaded)
    return loaded


@dataclass
class MiniLMConfig:
    """Configuration for MiniLM embedding model."""

    model_id: str = "sentence-transformers/all-MiniLM-L6-v2"
    model_path: Optional[str] = None  # Local path override
    device: str = "cpu"  # cpu or cuda  — 22 MB model, CPU is fine
    max_seq_length: int = 256
    normalize: bool = True


class MiniLMHandler:
    """
    Handler for all-MiniLM-L6-v2 sentence embeddings.

    Uses sentence-transformers for encoding text into 384-dim vectors.
    Extremely lightweight (~22 MB) so it can stay loaded.
    """

    EMBEDDING_DIM = 384

    def __init__(self, config: Optional[MiniLMConfig] = None):
        self.config = config or MiniLMConfig()
        self.model = None  # SentenceTransformer instance
        self._loaded = False
        self._loading = False
        self._fallback_mode = False
        self._lock = asyncio.Lock()
        self._vector_lock = asyncio.Lock()

    # ── Properties ───────────────────────────────────────────────────────
    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def memory_usage_mb(self) -> float:
        if not self._loaded:
            return 0.0
        return 0.0 if self._fallback_mode else 25.0

    # ── Lifecycle ────────────────────────────────────────────────────────
    async def load(self) -> None:
        """Load the SentenceTransformer model."""
        async with self._lock:
            if self._loaded:
                return
            self._loading = True
            try:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(None, self._load_sync)
                self._loaded = True
                logger.info(
                    "✅ MiniLM loaded (%s, device=%s)",
                    self.config.model_id,
                    self.config.device,
                )
            except Exception as e:
                # Allow offline/benchmark runs to proceed without the heavy dependency.
                self._fallback_mode = True
                self.model = None
                self._loaded = True
                logger.warning(
                    "MiniLM unavailable (%s). Falling back to hashing embeddings. Error: %s",
                    self.config.model_id,
                    e,
                )
            finally:
                self._loading = False

    def _load_sync(self) -> None:
        if self.config.model_path:
            from sentence_transformers import SentenceTransformer

            self.model = SentenceTransformer(
                self.config.model_path, device=self.config.device
            )
            self.model.max_seq_length = self.config.max_seq_length
            return
        from api.services.embedding_service_v3 import get_shared_sentence_transformer

        self.model = get_shared_sentence_transformer(
            self.config.model_id, self.config.device
        )

    async def unload(self) -> None:
        async with self._lock:
            self.model = None
            self._loaded = False
            self._fallback_mode = False
            logger.info("MiniLM unloaded")

    # ── Core operations ──────────────────────────────────────────────────
    async def encode(
        self,
        texts: Union[str, List[str]],
        normalize: Optional[bool] = None,
    ) -> np.ndarray:
        """
        Encode text(s) into embedding vectors.

        Args:
            texts: Single string or list of strings.
            normalize: Override config normalize setting.

        Returns:
            numpy array of shape (n_texts, 384).
        """
        if not self._loaded:
            await self.load()

        if isinstance(texts, str):
            texts = [texts]

        do_normalize = normalize if normalize is not None else self.config.normalize

        if self._fallback_mode or self.model is None:
            embeddings = _hashing_encode(texts, dim=self.EMBEDDING_DIM)
            if do_normalize:
                embeddings = _l2_normalize(embeddings)
            return embeddings

        loop = asyncio.get_running_loop()
        embeddings = await loop.run_in_executor(
            None,
            lambda: self.model.encode(
                texts,
                normalize_embeddings=do_normalize,
                show_progress_bar=False,
            ),
        )
        return embeddings

    def _cached_vectors(self, keys: List[tuple]) -> List[Optional[np.ndarray]]:
        return [_vector_cache.get(k) for k in keys]

    async def _candidate_vectors(self, texts: List[str]) -> np.ndarray:
        if not self._loaded:
            await self.load()
        space = (self.config.model_id, self._fallback_mode or self.model is None)
        keys = [(space, t) for t in texts]
        vecs = self._cached_vectors(keys)
        if any(v is None for v in vecs):
            # One encode at a time: after a restart every concurrent request misses on the same
            # catalog, and N parallel encodes of it saturate the 2 vCPUs for N x the time. The
            # ones that wait here find the vectors the first one just stored.
            async with self._vector_lock:
                vecs = self._cached_vectors(keys)
                missing = [i for i, v in enumerate(vecs) if v is None]
                if missing:
                    fresh = await self.encode([texts[i] for i in missing], normalize=True)
                    for i, v in zip(missing, fresh):
                        # a copy, not a view: a view keeps the whole batch array alive
                        vecs[i] = np.array(v, dtype=np.float32)
                        if len(texts[i]) <= _VECTOR_KEY_MAX_CHARS:
                            _vector_cache[keys[i]] = vecs[i]
        for k in keys:
            if k in _vector_cache:
                _vector_cache.move_to_end(k)
        while len(_vector_cache) > _VECTOR_CACHE_MAX:
            _vector_cache.popitem(last=False)
        return np.asarray(vecs, dtype=np.float32)

    async def similarity(
        self, query: str, candidates: List[str]
    ) -> List[Dict[str, Any]]:
        """
        Compute cosine similarity between a query and candidate texts.

        Returns:
            List of {"text": str, "score": float} sorted by descending score.
        """
        if not candidates:
            return []

        query_vec = (await self.encode([query], normalize=True))[0]
        candidate_vecs = await self._candidate_vectors(candidates)

        scores = candidate_vecs @ query_vec  # cos-sim (already normalized)

        results = [
            {"text": candidates[i], "score": float(scores[i])}
            for i in range(len(candidates))
        ]
        results.sort(key=lambda r: r["score"], reverse=True)
        return results

    async def invoke(
        self,
        task: str = "encode",
        **params: Any,
    ) -> Dict[str, Any]:
        """
        Gateway-compatible invoke interface.

        Supported tasks:
        - encode: {"texts": [...]} -> {"embeddings": [...]}
        - similarity: {"query": "...", "candidates": [...]} -> {"results": [...]}
        """
        try:
            if task in ("encode", "embed"):
                texts = params.get("texts") or params.get("text", "")
                embeddings = await self.encode(texts)
                return {
                    "success": True,
                    "data": {
                        "embeddings": embeddings.tolist(),
                        "dim": self.EMBEDDING_DIM,
                    },
                }

            if task in ("similarity", "semantic_search"):
                query = params.get("query", "")
                candidates = params.get("candidates", [])
                results = await self.similarity(query, candidates)
                return {
                    "success": True,
                    "data": {"results": results},
                }

            return {"success": False, "error": f"Unknown task: {task}"}

        except Exception as e:
            logger.error("MiniLM invoke error: %s", e)
            return {"success": False, "error": str(e)}


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    denom = np.linalg.norm(vectors, axis=1, keepdims=True)
    denom[denom == 0.0] = 1.0
    return vectors / denom


def _hashing_encode(texts: List[str], dim: int) -> np.ndarray:
    """Dependency-free embedding via hashing trick.

    Not a semantic model; robust fallback for offline benchmarks.
    """
    vectors = np.zeros((len(texts), dim), dtype=np.float32)
    for row, text in enumerate(texts):
        for token in (text or "").lower().split():
            h = hash(token)
            idx = h % dim
            sign = 1.0 if (h & 1) == 0 else -1.0
            vectors[row, idx] += sign
    return vectors
