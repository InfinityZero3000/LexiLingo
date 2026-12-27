#!/usr/bin/env python3
"""Acceptance check for a change of embedding runtime: PyTorch reference against the ONNX encoder.

    python scripts/compare_embeddings.py collect --out DIR/texts.json
    <python with sentence-transformers> scripts/compare_embeddings.py encode --backend torch --texts DIR/texts.json --out DIR/torch.npz
    python scripts/compare_embeddings.py encode --backend onnx --texts DIR/texts.json --out DIR/onnx.npz
    python scripts/compare_embeddings.py compare --texts DIR/texts.json --reference DIR/torch.npz --candidate DIR/onnx.npz
    <python> scripts/compare_embeddings.py bench --backend torch|onnx --texts DIR/texts.json

`compare` exits 1 unless every cosine is >= 0.999, every top-1 matches and no threshold decision flips.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MIN_COSINE = 0.999


def _jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _queries() -> list[str]:
    """Learner sentences from repo data, sampled with a fixed seed."""
    rng = random.Random(7)
    data = ROOT / "data"
    pairs = _jsonl(data / "corpora" / "parallel_en_vi" / "pairs.jsonl")
    gec = _jsonl(data / "corpora" / "gec_pairs" / "gec_pairs.jsonl")
    topics = json.loads((data / "eval" / "topic_paraphrases.json").read_text(encoding="utf-8"))
    qa = _jsonl(data / "eval" / "kg_grounded_qa.jsonl")
    out = [row["original"] for row in rng.sample(gec, 120)]
    out += [row["en"] for row in rng.sample(pairs, 60)]
    out += [row["vi"] for row in rng.sample(pairs, 100)]
    out += rng.sample([q for topic in topics for q in topic["queries"]], 60)
    out += [row[key] for row in rng.sample(qa, 40) for key in ("question", "question_en") if row.get(key)]
    for size in (20, 40, 80):
        for key in ("en", "vi"):
            out += [" ".join(row[key] for row in rng.sample(pairs, size)) for _ in range(4)]
    out += [
        "", "   ", "🙂", "I love English 🎉🔥", "Tôi thích học tiếng Anh 😊",
        "Đường đến trường của em rất đẹp.", unicodedata.normalize("NFD", "Đường đến trường của em rất đẹp."),
        "WHEN DO I USE A AND AN?", "khi nào dùng a và an", "khi nao dung a va an",
        "你好, how are you?", "a" * 500, "  Can you explain the present perfect?  \n",
        "Can you explain when to use a and an?", "What is the difference between since and for?",
        "Why is it 'she goes' and not 'she go'?", "I has a car yesterday and I go to school.",
    ]
    return out


def collect(args: argparse.Namespace) -> int:
    os.environ.setdefault("KUZU_DB_PATH", str(args.out.parent / "kuzu_compare.db"))
    from api.services.kg_service_v3 import KnowledgeGraphServiceV3
    from api.services.rec_graph.nodes import _item_text, _profile_text
    from api.services.trace_cag.concept_cards import CARD_CONCEPT_DESCRIPTIONS, description_text

    concepts = KnowledgeGraphServiceV3().get_concepts()
    chunks = [
        chunk.strip()
        for file in sorted((ROOT / "data" / "external_docs").iterdir())
        if file.suffix in (".md", ".txt")
        for chunk in file.read_text(encoding="utf-8").split("\n\n")
        if len(chunk.strip()) >= 40
    ]
    items: list[str] = []
    profiles: list[str] = []
    rng = random.Random(11)
    for file in sorted((ROOT.parent / "backend-service" / "content" / "courses").glob("*.json")):
        course = json.loads(file.read_text(encoding="utf-8"))
        course = course.get("course", course)
        items.append(_item_text({**course, "topic": course.get("category") or course.get("topic")}))
    for level in ("A1", "A2", "B1", "B2", "C1"):
        for skill in ("grammar", "vocabulary", "listening", "reading"):
            goal = rng.choice(["travel", "work", "ielts", "daily conversation"])
            profiles.append(_profile_text({"level": level, "weak_skills": [skill], "goals": [goal], "interests": [goal]}))
    ids = list(concepts)
    data = {
        "concept_ids": ids,
        "concepts": [f"{concepts[i].get('title', i)}. {concepts[i].get('keywords', '')}".strip() for i in ids],
        # retrieve.py's MiniLM fallback scores "id label" strings.
        "labels": [f"{i} {concepts[i].get('title', '')}" for i in rng.sample(ids, min(2000, len(ids)))],
        "cards": [description_text(i) for i in sorted(CARD_CONCEPT_DESCRIPTIONS)],
        "chunks": chunks,
        "items": items,
        "profiles": profiles,
        "queries": _queries(),
    }
    args.out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print({key: len(value) for key, value in data.items()})
    return 0


def _load(backend: str, threads: int):
    """(encode(texts, batch_size), effective max_seq_length) for one runtime."""
    if backend == "torch":
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(threads)
        model = SentenceTransformer(MODEL, device="cpu")

        def encode(texts, batch_size=32):
            return model.encode(texts, normalize_embeddings=True, batch_size=batch_size, show_progress_bar=False)

        return encode, model.max_seq_length
    os.environ["MINILM_ONNX_THREADS"] = str(threads)
    from api.services.onnx_encoder import OnnxSentenceEncoder, default_model_dir

    encoder = OnnxSentenceEncoder(default_model_dir())
    return encoder.encode, encoder.max_seq_length


SETS = ("concepts", "labels", "cards", "chunks", "items", "profiles", "queries")


def encode(args: argparse.Namespace) -> int:
    data = json.loads(args.texts.read_text(encoding="utf-8"))
    run, max_length = _load(args.backend, args.threads)
    vectors = {}
    for name in SETS:
        started = time.perf_counter()
        vectors[name] = np.asarray(run(data[name]), dtype=np.float32)
        print(f"{args.backend} {name}: {len(data[name])} texts in {time.perf_counter() - started:.1f}s", flush=True)
    # One at a time too: a chat turn encodes a single query, without batch padding.
    vectors["single"] = np.stack([np.asarray(run([text])[0], dtype=np.float32) for text in data["queries"]])
    np.savez(args.out, **vectors)
    print(f"max_seq_length={max_length}")
    return 0


class _Gate:
    def __init__(self) -> None:
        self.failed = False

    def threshold(self, name: str, ref: np.ndarray, new: np.ndarray, value: float) -> None:
        """`ref` and `new` are same-shaped scores; a flip is a different side of `value`."""
        flips = np.argwhere((ref >= value) != (new >= value))
        near = int((np.abs(ref - value) < 0.001).sum())
        print(f"  {name} >= {value}: {ref.size} decisions, {int((ref >= value).sum())} pass, "
              f"{len(flips)} flips, {near} within 0.001 of the threshold")
        for index in flips[:20]:
            key = tuple(index)
            print(f"      flip at {key}: reference {ref[key]:.6f} -> {new[key]:.6f}")
        self.failed |= len(flips) > 0

    def top1(self, name: str, ref: np.ndarray, new: np.ndarray) -> None:
        a, b = ref.argmax(axis=1), new.argmax(axis=1)
        rows = np.arange(len(a))
        # Identical catalogue texts tie exactly; picking the other twin is not a different answer.
        real = [int(i) for i in np.flatnonzero(a != b) if ref[i, a[i]] - ref[i, b[i]] > 1e-6]
        print(f"  top-1 over {name}: {len(rows)} queries, {int((a != b).sum())} index differences, "
              f"{len(real)} real (score gap > 1e-6 in the reference)")
        for i in real[:20]:
            print(f"      query {i}: reference #{a[i]} {ref[i, a[i]]:.6f}, new #{b[i]} scored {ref[i, b[i]]:.6f} there")
        self.failed |= bool(real)


def compare(args: argparse.Namespace) -> int:
    data = json.loads(args.texts.read_text(encoding="utf-8"))
    ref, new = dict(np.load(args.reference)), dict(np.load(args.candidate))
    gate = _Gate()
    print("cosine between runtimes")
    lowest = 1.0
    for name in (*SETS, "single"):
        cos = (ref[name] * new[name]).sum(axis=1) / (
            np.linalg.norm(ref[name], axis=1) * np.linalg.norm(new[name], axis=1))
        lowest = min(lowest, float(cos.min()))
        print(f"  {name}: n={len(cos)} min={cos.min():.7f} mean={cos.mean():.7f} "
              f"max |component diff|={np.abs(ref[name] - new[name]).max():.2e}")
    gate.failed |= lowest < MIN_COSINE
    print(f"  overall min={lowest:.7f} (required {MIN_COSINE})")

    topics = [i for i, cid in enumerate(data["concept_ids"]) if cid.startswith("topic:")]
    for label, query in (("batched queries", "queries"), ("single queries", "single")):
        print(label)
        scores = {name: (ref[query] @ ref[name].T, new[query] @ new[name].T)
                  for name in ("concepts", "cards", "chunks", "labels")}
        gate.top1("concepts", *scores["concepts"])
        gate.top1("cards", *scores["cards"])
        if topics:
            a, b = (s[:, topics] for s in scores["concepts"])
            gate.top1("topics", a, b)
            gate.threshold("topic route", a.max(axis=1), b.max(axis=1), 0.40)
        gate.threshold("retrieval min_similarity", *scores["concepts"], 0.30)
        gate.threshold("concept card similarity", scores["cards"][0].max(axis=1), scores["cards"][1].max(axis=1), 0.31)
        margins = [np.diff(np.sort(s, axis=1)[:, -2:], axis=1)[:, 0] for s in scores["cards"]]
        gate.threshold("concept card margin", *margins, 0.11)
        gate.threshold("document intelligence", *scores["chunks"], 0.70)
        gate.threshold("retrieve fallback", *scores["labels"], 0.30)
        gate.threshold("retrieve fallback rapid", *scores["labels"], 0.35)
    print("recommendations")
    gate.threshold("rec_graph similar", ref["profiles"] @ ref["items"].T, new["profiles"] @ new["items"].T, 0.40)
    print("GATE:", "FAIL" if gate.failed else "PASS")
    return 1 if gate.failed else 0


def _rss_mb() -> float:
    import psutil

    return psutil.Process().memory_info().rss / 1024 / 1024


def bench(args: argparse.Namespace) -> int:
    """Run in a fresh process per backend."""
    import resource

    data = json.loads(args.texts.read_text(encoding="utf-8"))
    base = _rss_mb()
    started = time.perf_counter()
    run, _ = _load(args.backend, args.threads)
    run(["warm up"])
    load = time.perf_counter() - started
    loaded = _rss_mb()
    queries = [q for q in data["queries"] if len(q) < 300][:100]
    started = time.perf_counter()
    for query in queries:
        run([query])
    single = (time.perf_counter() - started) / len(queries) * 1000
    after_queries = _rss_mb()
    catalogue = data["concepts"][:: max(1, len(data["concepts"]) // args.sample)]
    started = time.perf_counter()
    run(catalogue)
    rate = len(catalogue) / (time.perf_counter() - started)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)
    print(json.dumps({
        "backend": args.backend, "threads": args.threads, "load_s": round(load, 2),
        "rss_before_mb": round(base), "rss_loaded_mb": round(loaded),
        "rss_after_queries_mb": round(after_queries), "rss_after_batch_mb": round(_rss_mb()),
        "peak_rss_mb": round(peak), "single_query_ms": round(single, 1),
        "catalogue_texts_per_s": round(rate, 1), "catalogue_sample": len(catalogue),
        "full_catalogue_estimate_s": round(len(data["concepts"]) / rate),
    }))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("collect")
    command.add_argument("--out", type=Path, required=True)
    command.set_defaults(func=collect)
    command = sub.add_parser("compare")
    for name in ("--texts", "--reference", "--candidate"):
        command.add_argument(name, type=Path, required=True)
    command.set_defaults(func=compare)
    for name, func in (("encode", encode), ("bench", bench)):
        command = sub.add_parser(name)
        command.add_argument("--backend", choices=("torch", "onnx"), required=True)
        command.add_argument("--texts", type=Path, required=True)
        command.add_argument("--threads", type=int, default=2)
        command.set_defaults(func=func)
        if name == "encode":
            command.add_argument("--out", type=Path, required=True)
        else:
            command.add_argument("--sample", type=int, default=1000)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
