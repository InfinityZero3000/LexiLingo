from __future__ import annotations

import math
import random
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any

HUMAN_MIN, HUMAN_MAX = 1.0, 5.0
CLEAR_FAIL_MAX = 2.0
MIN_DROP = 15.0


def average_ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    rx, ry = average_ranks(xs), average_ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    sy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy)


def human_to_100(score: float) -> float:
    return 100 * (score - HUMAN_MIN) / (HUMAN_MAX - HUMAN_MIN)


def stratified_sample(
    rows: Sequence[dict[str, Any]], n: int, seed: int, key: Callable[[dict[str, Any]], Any]
) -> list[dict[str, Any]]:
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    rng = random.Random(seed)
    for members in groups.values():
        rng.shuffle(members)
    picked: list[dict[str, Any]] = []
    queues = [groups[k] for k in sorted(groups, key=str)]
    while len(picked) < n and any(queues):
        for queue in queues:
            if queue and len(picked) < n:
                picked.append(queue.pop())
    return picked


def shuffle_words(text: str, seed: int) -> str:
    words = text.split()
    random.Random(seed).shuffle(words)
    return " ".join(words)


def repeat_phrase(text: str) -> str:
    words = text.split()
    return " ".join(words[:2] * min(60, max(6, len(words) // 2))) if len(words) >= 2 else text


def keyboard_noise(text: str) -> str:
    return re.sub(r"[aeiou]", "", text)


PERTURBATIONS: dict[str, Callable[[str, int], str]] = {
    "shuffled_words": shuffle_words,
    "repeated_phrase": lambda text, _seed: repeat_phrase(text),
    "no_vowels": lambda text, _seed: keyboard_noise(text),
}


def agreement_summary(
    pairs: Sequence[tuple[float, float]], clear_fail_max: float = CLEAR_FAIL_MAX
) -> dict[str, Any]:
    ai = [a for a, _ in pairs]
    human = [h for _, h in pairs]
    targets = [human_to_100(h) for h in human]
    fails = [a for a, h in pairs if h <= clear_fail_max]
    return {
        "n": len(pairs),
        "spearman": spearman(ai, human),
        "mae_linear_map": (
            sum(abs(a - t) for a, t in zip(ai, targets)) / len(pairs) if pairs else None
        ),
        "clear_fail_n": len(fails),
        "clear_fail_pass_rate": (
            sum(1 for a in fails if a >= 70) / len(fails) if fails else None
        ),
    }


def perturbation_summary(
    original: Sequence[float | None], degraded: dict[str, Sequence[float | None]]
) -> dict[str, dict[str, Any]]:
    report: dict[str, dict[str, Any]] = {}
    for name, scores in degraded.items():
        both = [(o, d) for o, d in zip(original, scores) if o is not None]
        graded = [(o, d) for o, d in both if d is not None]
        report[name] = {
            "n": len(both),
            "abstained": len(both) - len(graded),
            "dropped_by_min": sum(1 for o, d in graded if o - d >= MIN_DROP),
            "still_passing": sum(1 for _, d in graded if d >= 70),
        }
    return report


def score_band(score: float) -> int:
    return 1 + round(max(0.0, min(100.0, score)) / 25)


def quadratic_weighted_kappa(
    first: Sequence[int], second: Sequence[int], low: int = 1, high: int = 5
) -> float | None:
    if len(first) != len(second) or not first:
        return None
    size = high - low + 1
    observed = [[0.0] * size for _ in range(size)]
    for a, b in zip(first, second):
        observed[min(max(a, low), high) - low][min(max(b, low), high) - low] += 1
    total = len(first)
    rows = [sum(row) for row in observed]
    cols = [sum(observed[i][j] for i in range(size)) for j in range(size)]
    num = den = 0.0
    for i in range(size):
        for j in range(size):
            weight = ((i - j) / (size - 1)) ** 2
            num += weight * observed[i][j]
            den += weight * rows[i] * cols[j] / total
    return None if den == 0 else 1 - num / den


def bootstrap_ci(
    pairs: Sequence[tuple[float, float]],
    statistic: Callable[[Sequence[float], Sequence[float]], float | None],
    *,
    resamples: int = 2000,
    seed: int = 42,
) -> tuple[float, float] | None:
    if len(pairs) < 10:
        return None
    rng = random.Random(seed)
    values: list[float] = []
    for _ in range(resamples):
        drawn = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        value = statistic([a for a, _ in drawn], [b for _, b in drawn])
        if value is not None:
            values.append(value)
    if len(values) < resamples // 2:
        return None
    values.sort()
    return values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]
