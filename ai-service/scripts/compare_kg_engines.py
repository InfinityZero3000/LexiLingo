"""Build the graph with both engines from the same files and report every difference.

    python -m scripts.compare_kg_engines [--work-dir DIR] [--seeds 400]

The Kuzu graph is built fresh in the work directory; the live database is never opened. Exits 1 on a difference.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import subprocess
import sys
import tempfile
import time
from typing import Any


def rss_mb() -> float:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, check=True)
    return int(out.stdout) / 1024


def build(engine: str, work_dir: str) -> tuple[Any, float, float]:
    os.environ["TRACECAG_KG_ENGINE"] = engine
    from api.core.config import settings
    from api.services.kg_service_v3 import KnowledgeGraphServiceV3

    # Same metadata file name inside each directory, so both engines hash the same content.
    settings.KUZU_DB_PATH = os.path.join(work_dir, engine, "graph.db")
    before, started = rss_mb(), time.monotonic()
    service = KnowledgeGraphServiceV3()
    return service, time.monotonic() - started, rss_mb() - before


async def walks(service: Any, seeds: list[str]) -> tuple[list[Any], float]:
    started = time.monotonic()
    out = []
    for i in range(0, len(seeds), 2):
        # A mastery map skips the shared Redis cache, so the engine itself answers.
        hits = await service.expand_best_first(seeds[i : i + 2], learner_level="A2", mastery={"-": 0.5})
        out.append([(n.id, n.type) for n in hits.expanded_nodes])
    return out, (time.monotonic() - started) / max(1, len(out)) * 1000


async def compare(work_dir: str, sample: int) -> int:
    memory, memory_seconds, memory_mb = build("memory", work_dir)
    kuzu, kuzu_seconds, kuzu_mb = build("kuzu", work_dir)
    print(f"load   memory {memory_seconds:.1f}s +{memory_mb:.0f} MB   kuzu {kuzu_seconds:.1f}s +{kuzu_mb:.0f} MB")
    failures = 0

    def check(name: str, a: Any, b: Any) -> None:
        nonlocal failures
        failures += a != b
        print(f"{'same' if a == b else 'DIFF':5}{name}")

    concepts = memory.get_concepts()
    check(f"concepts ({len(concepts)})", concepts, kuzu.get_concepts())
    edges, kuzu_edges = sorted(memory.edge_rows()), sorted(tuple(r) for r in kuzu.edge_rows())
    check(f"edges ({len(edges)})", edges, kuzu_edges)
    ordered = lambda index: {key: sorted(ids) for key, ids in index.items()}  # noqa: E731
    check("topic members", ordered(memory.get_topic_members()), ordered(kuzu.get_topic_members()))
    check("prerequisites", ordered(memory.get_file_prerequisites()), ordered(kuzu.get_file_prerequisites()))
    check("content version", memory.get_kg_content_version(), kuzu.get_kg_content_version())
    same = capped = 0
    for concept_id in concepts:
        a = [tuple(r) for r in await memory._neighbors(concept_id)]
        b = [tuple(r) for r in await kuzu._neighbors(concept_id)]
        same += a == b
        capped += a != b and len(a) == 50
    print(f"     neighbours in the same order: {same}/{len(concepts)}; hubs cut at 50 that differ: {capped}")
    seeds = random.Random(42).sample(sorted({edge[0] for edge in edges}), min(sample, len(concepts)))
    a, memory_ms = await walks(memory, seeds)
    b, kuzu_ms = await walks(kuzu, seeds)
    print(f"     walks identical: {sum(x == y for x, y in zip(a, b))}/{len(a)}"
          f"   memory {memory_ms:.2f} ms   kuzu {kuzu_ms:.2f} ms each")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir")
    parser.add_argument("--seeds", type=int, default=400)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        sys.exit(asyncio.run(compare(args.work_dir or temporary, args.seeds)))
