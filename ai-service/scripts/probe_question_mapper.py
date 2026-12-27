"""Diagnostic: rank questions through the card mapper's own code path and through a fresh model. Read-only, no LLM."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_QUESTIONS = [
    "Can you explain when to use a and an?",
    "What is the passive voice?",
    "Hello Lexi!",
    "What does 'ubiquitous' mean?",
    "when I use in on at?",
    "explain present perfect continuous please",
]


def _fmt(r: tuple[str, float, float] | None) -> str:
    return "none" if r is None else f"{r[0].split('.')[-1]} sim={r[1]:.3f} margin={r[2]:.3f}"


def _unit(m: Any) -> Any:
    import numpy as np

    a = np.asarray(m, dtype=np.float32)
    return a / np.clip(np.linalg.norm(a, axis=-1, keepdims=True), 1e-9, None)


async def probe(questions: list[str], full: bool, out: Any = print) -> int:
    import numpy as np

    from api.core.config import settings
    from api.services.trace_cag import concept_cards as cc
    from api.services.trace_cag import retrieve

    if full:
        service = await retrieve._get_retrieval_v3()
        embedder = service.embedder
        out("embedder source: the real RetrievalServiceV3 singleton (built the same way as in chat)")
    else:
        from api.services.embedding_service_v3 import EmbeddingServiceV3

        embedder = EmbeddingServiceV3()
        retrieve._retrieval_v3_instance = type("Probe", (), {"embedder": embedder})()
        out("embedder source: a fresh EmbeddingServiceV3 (what the singleton holds as .embedder); use --full for the singleton")
    out(f"EMBEDDING_MODEL={settings.EMBEDDING_MODEL} device={settings.EMBEDDING_DEVICE} "
        f"GEMINI_API_KEY_set={bool(os.getenv('GEMINI_API_KEY', '').strip())} "
        f"TRACECAG_PREFER_CLOUD_LLM={os.getenv('TRACECAG_PREFER_CLOUD_LLM', 'true')}")
    out(f"thresholds sim>={cc.QUESTION_SIM_MIN} margin>={cc.QUESTION_MARGIN_MIN}")

    try:
        cached = await cc._description_matrix(embedder)
    except Exception as exc:
        out(f"cached description matrix FAILED: {type(exc).__name__}: {exc}")
        cached = None
    out(f"embedder _fallback_mode={getattr(embedder, '_fallback_mode', None)} reason={getattr(embedder, '_fallback_reason', None)}")
    if cached is None:
        out("no usable cached matrix; stopping")
        return 1
    ids, matrix = cached
    matrix = np.asarray(matrix)
    out(f"cached matrix: shape={matrix.shape} dtype={matrix.dtype} row0_norm={float(np.linalg.norm(matrix[0])):.4f}")

    # Same texts, a model built from scratch with no shared state.
    from api.services.onnx_encoder import OnnxSentenceEncoder, resolve_model_dir

    fresh = OnnxSentenceEncoder(resolve_model_dir(settings.EMBEDDING_MODEL))
    fresh_matrix = fresh.encode([cc.description_text(i) for i in ids], normalize_embeddings=True)
    row_cos = (_unit(matrix) * _unit(fresh_matrix)).sum(axis=1)
    out(f"description rows, cached vs fresh model: min cosine={float(row_cos.min()):.4f} mean={float(row_cos.mean()):.4f}")

    for q in questions:
        text = " ".join(q.split())
        retrieval_style = await asyncio.to_thread(embedder.embed_text, text.strip(), allow_cloud=False)
        fresh_vec = fresh.encode([text], normalize_embeddings=True)[0]
        problem = cc.vector_problem(retrieval_style, matrix.shape[1])
        out(f"\nQ: {q}")
        out(f"  live matrix + live embedder : {_fmt(cc.rank_vector(retrieval_style, matrix, ids))}"
            f"  (vector problem: {problem})")
        out(f"  live matrix + fresh query   : {_fmt(cc.rank_vector(fresh_vec, matrix, ids))}")
        out(f"  fresh matrix + fresh query  : {_fmt(cc.rank_vector(fresh_vec, fresh_matrix, ids))}")
        out(f"  query vector live vs fresh  : cosine={float(_unit(retrieval_style) @ _unit(fresh_vec)):.4f} "
            f"dtype={np.asarray(retrieval_style).dtype} shape={np.asarray(retrieval_style).shape}")
        outcome = await cc.map_question(q, retrieval_style)
        out(f"  map_question(retrieval vec) : reason={outcome.reason} top={outcome.top} sim={outcome.sim} "
            f"margin={outcome.margin} source={outcome.vec_source} flags={outcome.flags}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--question", action="append", help="repeatable; defaults to a built-in list")
    p.add_argument("--full", action="store_true", help="build the real retrieval singleton (slow: minutes on prod)")
    args = p.parse_args(argv)
    return asyncio.run(probe(args.question or DEFAULT_QUESTIONS, args.full))


if __name__ == "__main__":
    raise SystemExit(main())
