"""Rules for admin-reviewed prerequisite_of edges: cycle search and the approved-set version."""
from __future__ import annotations

import hashlib
from collections import defaultdict, deque
from collections.abc import Iterable

Pair = tuple[str, str]  # (prerequisite_id, dependent_id)

MIN_RATIONALE_CHARS = 20
MIN_REJECT_NOTE_CHARS = 10


def find_cycle(edges: Iterable[Pair], new_edge: Pair) -> list[str] | None:
    """Concept path that closes a loop if `new_edge` joins `edges`, else None.

    Edges run prerequisite -> dependent. Adding p -> d loops iff d already reaches p, so the
    path is d ... p followed by d again, which reads as "d leads to p, and p now leads to d".
    """
    prerequisite, dependent = new_edge
    children: dict[str, list[str]] = defaultdict(list)
    for a, b in edges:
        children[a].append(b)
    parent: dict[str, str | None] = {dependent: None}
    queue = deque([dependent])
    while queue:
        node = queue.popleft()
        if node == prerequisite:
            path = [node]
            while parent[path[-1]] is not None:
                path.append(parent[path[-1]])  # type: ignore[arg-type]
            path.reverse()
            return [*path, dependent]
        for child in children.get(node, ()):
            if child not in parent:
                parent[child] = node
                queue.append(child)
    return None


def approved_version(pairs: Iterable[Pair]) -> str:
    """Stable hash of the sorted pairs: changes exactly when the approved set changes."""
    body = "\n".join(f"{a}>{b}" for a, b in sorted(set(pairs)))
    return hashlib.sha256(body.encode()).hexdigest()[:16]
