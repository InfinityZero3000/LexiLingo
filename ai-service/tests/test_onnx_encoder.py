"""The ONNX MiniLM encoder, and what happens when its model is not there."""

import asyncio
import hashlib
import io
import sys
from pathlib import Path

import numpy as np
import pytest

from api.core.config import settings
from api.services import embedding_service_v3 as embeddings
from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler
from api.services.onnx_encoder import (
    DIMENSION,
    MAX_RUN_TOKENS,
    MODEL_NAME,
    OnnxSentenceEncoder,
    default_model_dir,
    missing_model_files,
    resolve_model_dir,
)

needs_model = pytest.mark.skipif(
    bool(missing_model_files(default_model_dir())), reason="run scripts/download_minilm.py"
)


@pytest.fixture
def no_model(monkeypatch, tmp_path):
    monkeypatch.setenv("MINILM_ONNX_DIR", str(tmp_path))
    monkeypatch.delenv("V3_FORCE_HASH_EMBEDDINGS", raising=False)
    monkeypatch.setattr(embeddings, "_SHARED_MODELS", {})


def test_a_missing_model_is_hash_embeddings_in_development(no_model, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    encoder, vectors = embeddings.EmbeddingServiceV3().encode_batch(["hello"])

    assert encoder == "hash-v1" and vectors.shape == (1, DIMENSION)


def test_a_missing_model_is_never_hash_embeddings_in_production(no_model, monkeypatch, caplog):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    service = embeddings.EmbeddingServiceV3()

    for _ in range(2):
        with pytest.raises(FileNotFoundError):
            service.encode_batch(["hello"])

    assert service._fallback_mode is False
    assert [record.levelname for record in caplog.records].count("ERROR") == 1


def test_the_gateway_handler_follows_the_same_rule(no_model, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    handler = MiniLMHandler(MiniLMConfig())

    with pytest.raises(FileNotFoundError):
        asyncio.run(handler.encode("hello"))
    assert handler.is_loaded is False

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert asyncio.run(handler.encode("hello")).shape == (1, DIMENSION)


def test_only_the_bundled_model_or_a_directory_resolves(tmp_path, monkeypatch):
    monkeypatch.delenv("MINILM_ONNX_DIR", raising=False)

    assert resolve_model_dir(MODEL_NAME) == default_model_dir()
    assert resolve_model_dir("all-MiniLM-L6-v2") == default_model_dir()
    assert resolve_model_dir(str(tmp_path)) == tmp_path
    with pytest.raises(ValueError):
        resolve_model_dir("intfloat/multilingual-e5-small")


def test_a_download_with_the_wrong_hash_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", [str(Path(__file__).parents[1] / "scripts"), *sys.path])
    import download_minilm

    monkeypatch.setattr(download_minilm.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"tampered"))

    with pytest.raises(RuntimeError, match="does not match"):
        download_minilm.download(tmp_path)
    assert list(tmp_path.iterdir()) == []

    good = hashlib.sha256(b"tampered").hexdigest()
    monkeypatch.setattr(download_minilm, "FILES", ((good, "onnx/model.onnx", "model.onnx"),))
    download_minilm.download(tmp_path)
    assert (tmp_path / "model.onnx").read_bytes() == b"tampered"


@needs_model
def test_real_model_vectors_are_unit_float32_and_independent_of_batching():
    encoder = OnnxSentenceEncoder(default_model_dir())
    texts = ["hello", "", "Tôi đang học tiếng Anh 🙂", "word " * 600, "  hello  "]

    vectors = encoder.encode(texts, batch_size=2)

    assert vectors.shape == (5, DIMENSION) and vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    assert np.allclose(vectors, [encoder.encode(t) for t in texts], atol=1e-5)
    assert np.allclose(vectors[0], vectors[4], atol=1e-6)


@needs_model
def test_real_model_reads_256_tokens():
    encoder = OnnxSentenceEncoder(default_model_dir())
    head = "apple " * 200

    # Token 201 onwards is past tokenizer.json's own 128 and must still count; past 256 it must not.
    assert not np.allclose(encoder.encode(head), encoder.encode(head + "car " * 40), atol=1e-4)
    assert np.allclose(encoder.encode("apple " * 260), encoder.encode("apple " * 260 + "car " * 40), atol=1e-5)


class _FakeEncoding:
    def __init__(self, ids: list[int]) -> None:
        self.ids = ids
        self.attention_mask = [1] * len(ids)
        self.type_ids = [0] * len(ids)


@pytest.mark.parametrize("width, largest_run", [(256, 4), (16, 32), (2000, 1)])
def test_long_texts_run_in_smaller_batches_and_keep_their_order(width, largest_run):
    runs = []

    class Tokenizer:
        def encode_batch(self, texts):
            return [_FakeEncoding([int(text)] * width) for text in texts]

    class Session:
        def run(self, _names, feed):
            runs.append(feed["input_ids"].shape)
            hidden = np.zeros((*feed["input_ids"].shape, DIMENSION), dtype=np.float32)
            np.put_along_axis(hidden, feed["input_ids"][:, :, None], 1.0, axis=2)
            return [hidden]

    encoder = OnnxSentenceEncoder.__new__(OnnxSentenceEncoder)
    encoder._tokenizer, encoder._session, encoder._inputs = Tokenizer(), Session(), {"input_ids"}

    vectors = encoder.encode([str(i) for i in range(40)])

    assert vectors.argmax(axis=1).tolist() == list(range(40))
    assert max(rows for rows, _ in runs) == largest_run
    assert all(rows == 1 or rows * tokens <= MAX_RUN_TOKENS for rows, tokens in runs)
