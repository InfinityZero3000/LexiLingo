"""all-MiniLM-L6-v2 on ONNX Runtime: the `.encode` subset of SentenceTransformer this service uses."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

import numpy as np

if TYPE_CHECKING:
    from tokenizers import Encoding

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
# Part of every cached-vector key: change it whenever the same text would encode differently.
ENCODER_ID = "onnx-fp32-1110a243"
# sentence_bert_config.json's value, which overrides the 128 written into tokenizer.json.
MAX_SEQ_LENGTH = 256
DIMENSION = 384
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "models" / "all-MiniLM-L6-v2"
# The container is limited to 2 CPUs, but cpu_count() reports the host's.
_MAX_THREADS = 2
# Padded tokens per model run. The memory arena keeps its largest run for the life of the process:
# 32 texts of 256 tokens left the catalogue encode holding ~900 MB, 1024 tokens ~440 MB.
MAX_RUN_TOKENS = 1024


def default_model_dir() -> Path:
    return Path(os.getenv("MINILM_ONNX_DIR") or DEFAULT_MODEL_DIR)


def resolve_model_dir(model_name: str) -> Path:
    """A directory is used as it is; the one bundled model resolves to where the image ships it."""
    if Path(model_name).is_dir():
        return Path(model_name)
    if model_name.removeprefix("sentence-transformers/") != MODEL_NAME.removeprefix("sentence-transformers/"):
        raise ValueError(f"only {MODEL_NAME} or a local model directory is supported, not {model_name!r}")
    return default_model_dir()


def missing_model_files(model_dir: Path) -> list[Path]:
    return [path for path in (model_dir / "model.onnx", model_dir / "tokenizer.json") if not path.is_file()]


def _threads() -> int:
    configured = os.getenv("MINILM_ONNX_THREADS", "")
    if configured.isdigit() and int(configured) > 0:
        return int(configured)
    return min(_MAX_THREADS, os.cpu_count() or 1)


class OnnxSentenceEncoder:
    """Mean-pooled, L2-normalised float32 vectors. Never mutated after init, so threads share one."""

    max_seq_length = MAX_SEQ_LENGTH

    def __init__(self, model_dir: Path) -> None:
        missing = missing_model_files(model_dir)
        if missing:
            raise FileNotFoundError(
                f"MiniLM model files missing: {', '.join(map(str, missing))} "
                "(run scripts/download_minilm.py)"
            )
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=self.max_seq_length)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = _threads()
        options.inter_op_num_threads = 1
        # Spinning threads burn the container's CPU quota. The memory arena stays on: without it a
        # catalogue batch peaked ~400 MB higher.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._session = ort.InferenceSession(
            str(model_dir / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {node.name for node in self._session.get_inputs()}

    def encode(
        self,
        texts: str | Sequence[str],
        normalize_embeddings: bool = True,
        batch_size: int = 32,
        show_progress_bar: bool = False,
    ) -> np.ndarray:
        """The model's own pipeline ends in a Normalize layer, so vectors are unit length either way."""
        single = isinstance(texts, str)
        rows = [texts] if single else list(texts)
        out = np.empty((len(rows), DIMENSION), dtype=np.float32)
        # Longest first, as SentenceTransformer batches: similar lengths share padding.
        order = sorted(range(len(rows)), key=lambda i: -len(rows[i]))
        for start in range(0, len(order), batch_size):
            batch = order[start : start + batch_size]
            out[batch] = self._encode_batch([str(rows[i]).strip() for i in batch])
        return out[0] if single else out

    def _encode_batch(self, texts: list[str]) -> np.ndarray:
        encodings = self._tokenizer.encode_batch(texts)
        step = max(1, MAX_RUN_TOKENS // len(encodings[0].ids))
        return np.concatenate([self._run(encodings[i : i + step]) for i in range(0, len(encodings), step)])

    def _run(self, encodings: list[Encoding]) -> np.ndarray:
        feed = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
        }
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        mask = feed["attention_mask"][:, :, None].astype(np.float32)
        pooled = (hidden * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)
        return pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
