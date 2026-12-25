"""The knowledge graph held in memory, built from the JSON files that are its source of truth.

Read-only after `load_files`, so many requests, and many replicas, can use it without a lock. It answers what the
Kuzu engine answered; `scripts/compare_kg_engines.py` checks that over the whole graph.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable, Iterator, Mapping
from sys import intern
from typing import Any

from api.services.kg_data_loader import (
    RuntimeKnowledgeIsolationError,
    clean_concept_rows,
    clean_edge_rows,
    drop_noisy_edges,
    file_md5,
    load_json_object,
    validate_runtime_knowledge_payload,
)

logger = logging.getLogger(__name__)


class MemoryGraph:
    def __init__(self) -> None:
        self._concepts: dict[str, tuple[str, str, str]] = {}
        # source -> ((target, relation), ...); inserting the same edge twice is a no-op, as MERGE was.
        self._out: dict[str, dict[tuple[str, str], None]] = {}

    def merge(self, *payloads: Mapping[str, Any]) -> None:
        """Every concept first, so an edge may point at a concept a later payload defines."""
        for payload in payloads:
            self._merge_concepts(payload)
        dropped = sum(self._merge_edges(payload) for payload in payloads)
        if dropped:
            logger.warning("[KG] %d edges name a concept that does not exist", dropped)

    def _merge_concepts(self, payload: Mapping[str, Any]) -> None:
        for row in clean_concept_rows(payload):
            self._concepts[intern(row["id"])] = (row["title"], row["keywords"], intern(row["level"]))

    def _merge_edges(self, payload: Mapping[str, Any]) -> int:
        dropped = 0
        for row in clean_edge_rows(payload):
            source, target = row["from"], row["to"]
            if source in self._concepts and target in self._concepts:
                self._out.setdefault(intern(source), {})[(intern(target), intern(row["relation"]))] = None
            else:
                dropped += 1
        return dropped

    def concept_rows(self) -> Iterator[tuple[str, str, str, str]]:
        for concept_id, (title, keywords, level) in self._concepts.items():
            yield concept_id, title, keywords, level

    def edge_rows(self) -> Iterator[tuple[str, str, str]]:
        for source, targets in self._out.items():
            for target, relation in targets:
                yield source, target, relation

    def neighbors(
        self, concept_id: str, limit: int, last: frozenset[str] = frozenset()
    ) -> list[tuple[str, str, str, str, str]]:
        """(target, relation, level, title, keywords) of up to `limit` out-edges, relations in `last` at the end.

        The order is fixed because it matters: a walk keeps the first relation it sees between two concepts, and
        2,478 pairs have several. Kuzu returned them, and cut hubs at the limit, in whatever order it stored them.
        """
        edges = sorted(self._out.get(concept_id, ()), key=lambda edge: (edge[1] in last, edge))
        rows = []
        for target, relation in edges[:limit]:
            title, keywords, level = self._concepts[target]
            rows.append((target, relation, level, title, keywords))
        return rows

    def concept_count(self) -> int:
        return len(self._concepts)

    def load_files(
        self, paths: Iterable[str], metadata_path: str, *, forbid_benchmark: bool
    ) -> None:
        """Merge the files in order and keep `metadata_path` as the Kuzu sync wrote it.

        The content version is a hash of that file and keys every concept card, so an unchanged graph must leave
        it byte for byte alone.
        """
        recorded: dict[str, str] = {}
        if os.path.exists(metadata_path):
            try:
                recorded = {str(k): str(v) for k, v in load_json_object(metadata_path).items()}
            except (OSError, ValueError) as exc:
                logger.warning("[KG] Failed loading sync metadata %s: %s", metadata_path, exc)
        current = dict(recorded)
        payloads = []
        for path in paths:
            try:
                payload = load_json_object(path)
                if forbid_benchmark:
                    validate_runtime_knowledge_payload(payload, source_path=path)
                if not isinstance(payload.get("concepts"), list):
                    continue
                payloads.append(drop_noisy_edges(path, payload))
                current[path] = file_md5(path)
            except RuntimeKnowledgeIsolationError:
                raise
            except (OSError, ValueError) as exc:
                logger.error("[KG] Failed loading %s: %s", path, exc)
        self.merge(*payloads)
        if current != recorded:
            temporary = f"{metadata_path}.{os.getpid()}.tmp"
            with open(temporary, "w", encoding="utf-8") as file:
                json.dump(current, file, indent=2)
            os.replace(temporary, metadata_path)
