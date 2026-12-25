"""Saved candidate vectors: what loads, and what is refused."""

from collections import OrderedDict

import numpy as np
import pytest

import api.services.handlers.minilm_handler as minilm

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DIM = minilm.MiniLMHandler.EMBEDDING_DIM


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(minilm, "_vector_cache", OrderedDict())
    monkeypatch.delenv("MINILM_MODEL_PATH", raising=False)


def _vec(x: float) -> np.ndarray:
    return np.full(DIM, x, dtype=np.float32)


def test_round_trip_keeps_only_real_model_vectors(tmp_path):
    path = str(tmp_path / "cache" / "v.npz")
    minilm._vector_cache[((MODEL, False), "a")] = _vec(0.1)
    minilm._vector_cache[((MODEL, True), "hashed")] = _vec(0.2)  # fallback vectors stay in memory

    assert minilm.save_vector_cache(path, MODEL) == 1
    minilm._vector_cache.clear()

    assert minilm.load_vector_cache(path, MODEL) == 1
    assert list(minilm._vector_cache) == [((MODEL, False), "a")]
    assert np.array_equal(minilm._vector_cache[((MODEL, False), "a")], _vec(0.1))


def test_an_empty_cache_does_not_overwrite_the_file(tmp_path):
    path = str(tmp_path / "v.npz")
    minilm._vector_cache[((MODEL, False), "a")] = _vec(0.1)
    minilm.save_vector_cache(path, MODEL)
    minilm._vector_cache.clear()

    assert minilm.save_vector_cache(path, MODEL) == 0
    assert minilm.load_vector_cache(path, MODEL) == 1


def test_vectors_of_another_model_are_ignored(tmp_path, monkeypatch):
    path = str(tmp_path / "v.npz")
    minilm._vector_cache[((MODEL, False), "a")] = _vec(0.1)
    minilm.save_vector_cache(path, MODEL)
    minilm._vector_cache.clear()

    assert minilm.load_vector_cache(path, "other/model") == 0
    monkeypatch.setenv("MINILM_MODEL_PATH", "/models/finetuned")  # same id, other weights
    assert minilm.load_vector_cache(path, MODEL) == 0
    assert not minilm._vector_cache


def test_missing_or_pickled_files_load_nothing(tmp_path):
    assert minilm.load_vector_cache(str(tmp_path / "absent.npz"), MODEL) == 0

    path = tmp_path / "pickled.npz"
    np.savez(path, vectors=np.zeros((1, DIM), dtype=np.float32), meta=np.array([{"x": 1}], dtype=object))
    with pytest.raises(ValueError):
        minilm.load_vector_cache(str(path), MODEL)  # allow_pickle=False refuses it


def test_a_vector_computed_in_this_process_wins_over_the_file(tmp_path):
    path = str(tmp_path / "v.npz")
    minilm._vector_cache[((MODEL, False), "a")] = _vec(0.1)
    minilm.save_vector_cache(path, MODEL)
    minilm._vector_cache[((MODEL, False), "a")] = _vec(0.9)

    minilm.load_vector_cache(path, MODEL)

    assert np.array_equal(minilm._vector_cache[((MODEL, False), "a")], _vec(0.9))
