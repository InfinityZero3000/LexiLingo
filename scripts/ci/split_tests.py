#!/usr/bin/env python3
"""Split the backend or Flutter test files into CI shards balanced by recorded run time."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEIGHTS = Path(__file__).with_name("test_weights.json")

# service directory, test directory, file name pattern (the runner's own discovery rule)
SUITES = {
    "backend": ("backend-service", "tests", "test_*.py"),
    "flutter": ("flutter-app", "test", "*_test.dart"),
}
# Run by the "Backend Checks" job against its own seeded database.
EXCLUDED = {"backend": {"tests/test_proficiency_api_integration.py"}, "flutter": set()}
LOG_LINE = {
    "backend": re.compile(r"(\S+Z) (tests/\S+?\.py)::"),
    "flutter": re.compile(r"(\S+Z) \d\d:\d\d \+\d+.*?flutter-app/(test/\S+?_test\.dart)"),
}


def test_files(suite: str, root: Path = ROOT) -> list[str]:
    service, tests, pattern = SUITES[suite]
    base = root / service
    found = (path.relative_to(base).as_posix() for path in (base / tests).rglob(pattern))
    return sorted(set(found) - EXCLUDED[suite])


def split(files: list[str], weights: dict[str, float], total: int) -> list[list[str]]:
    """Heaviest first onto the lightest shard; a file without a recorded time counts as the median."""
    default = statistics.median(weights.values()) if weights else 1.0
    shards: list[list[str]] = [[] for _ in range(total)]
    loads = [0.0] * total

    def cost(name: str) -> float:
        return max(weights.get(name, default), 0.1)

    for name in sorted(files, key=lambda item: (-cost(item), item)):
        lightest = loads.index(min(loads))
        shards[lightest].append(name)
        loads[lightest] += cost(name)
    return [sorted(shard) for shard in shards]


def durations(suite: str, log: Path) -> dict[str, float]:
    """Seconds per file from a downloaded job log: the gap before each result line belongs to its file."""
    seconds: dict[str, float] = {}
    previous = None
    for line in log.read_text(errors="replace").splitlines():
        match = LOG_LINE[suite].match(line)
        if not match or match[2] in EXCLUDED[suite]:
            continue
        stamp = datetime.fromisoformat(match[1][:26] + "+00:00")
        gap = (stamp - previous).total_seconds() if previous else 0.0
        seconds[match[2]] = seconds.get(match[2], 0.0) + gap
        previous = stamp
    return seconds


def record(suite: str, logs: list[Path]) -> None:
    """Replace the suite's weights with the average of the given job logs (all shards of the runs)."""
    seen: dict[str, list[float]] = {}
    for log in logs:
        for name, value in durations(suite, log).items():
            seen.setdefault(name, []).append(value)
    if not seen:
        sys.exit(f"no {suite} test results in {', '.join(map(str, logs))}")
    weights = json.loads(WEIGHTS.read_text()) if WEIGHTS.exists() else {}
    weights[suite] = {name: round(sum(v) / len(v), 1) for name, v in seen.items()}
    WEIGHTS.write_text(json.dumps(weights, indent=1, sort_keys=True) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("--shard", type=int, help="1-based shard to print")
    parser.add_argument("--total", type=int, help="number of shards")
    parser.add_argument("--record", type=Path, nargs="+", metavar="LOG", help="refresh the weights")
    args = parser.parse_args()
    if args.record:
        record(args.suite, args.record)
        return
    if not args.total or not args.shard or not 1 <= args.shard <= args.total:
        parser.error("need --shard and --total with 1 <= shard <= total")
    weights = json.loads(WEIGHTS.read_text())[args.suite]
    files = split(test_files(args.suite), weights, args.total)[args.shard - 1]
    if not files:
        # An empty list would make pytest and flutter run the whole suite.
        sys.exit(f"{args.suite} shard {args.shard}/{args.total} has no test files")
    print("\n".join(files))


if __name__ == "__main__":
    main()
