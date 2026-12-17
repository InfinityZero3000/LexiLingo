"""Read-only: how often did learner state reach a TRACE-CAG prompt? Aggregates tracecag_turn_metrics.

Usage:  python -m scripts.report_learner_overlay_metrics --since 2026-12-10 [--json]
        MONGODB_URI / MONGODB_DATABASE from env; nothing is written.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
from collections import Counter
from datetime import UTC, datetime
from typing import Any

SHARES = (
    ("learner_state_found", "learner state found", lambda r: r.get("learner_states_found", 0) > 0),
    ("late_state_found", "state found by late read", lambda r: r.get("learner_states_late", 0) > 0),
    ("struggling_hint", "struggling hint in prompt", lambda r: bool(r.get("struggling_hint"))),
    ("evidence_reordered", "evidence reordered by overlay", lambda r: bool(r.get("overlay_reordered"))),
    ("prerequisite_signal", "prerequisite signal", lambda r: r.get("prereq_known", 0) > 0),
    ("learner_state_degraded", "learner state degraded", lambda r: bool(r.get("learner_state_degraded"))),
)


def _dist(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "mean": round(statistics.mean(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 2),
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Shares are over fresh turns that carry the new fields; cached replies never reach the learner layer."""
    instrumented = [r for r in rows if "learner_states_found" in r]
    fresh = [r for r in instrumented if not r.get("cache_hit")]
    n = len(fresh)
    report: dict[str, Any] = {
        "turns": len(rows),
        "not_instrumented": len(rows) - len(instrumented),
        "cache_hits": len(instrumented) - n,
        "fresh_turns": n,
        "shares": {},
        "prereq_reasons": dict(Counter(r["prereq_reason"] for r in fresh if r.get("prereq_reason"))),
        "prereq_min_readiness": _dist([r["prereq_min_readiness"] for r in fresh if r.get("prereq_min_readiness") is not None]),
        "prereq_ms": _dist([r["prereq_ms"] for r in fresh if r.get("prereq_ms") is not None]),
        "learner_state_ms": _dist([r["learner_state_ms"] for r in fresh if r.get("learner_state_ms") is not None]),
        "reference_chars": _dist([r["reference_chars"] for r in fresh if r.get("reference_chars") is not None]),
    }
    for key, label, test in SHARES:
        count = sum(1 for r in fresh if test(r))
        report["shares"][key] = {"label": label, "count": count, "share": round(count / n, 4) if n else None}
    return report


def render(report: dict[str, Any]) -> str:
    lines = [
        f"turns {report['turns']}  (not instrumented {report['not_instrumented']}, "
        f"cache hits {report['cache_hits']}, fresh {report['fresh_turns']})",
        "",
        f"{'signal':<34}{'turns':>8}{'share':>9}",
    ]
    for item in report["shares"].values():
        share = "n/a" if item["share"] is None else f"{item['share'] * 100:.1f}%"
        lines.append(f"{item['label']:<34}{item['count']:>8}{share:>9}")
    lines.append("")
    for key in ("prereq_min_readiness", "prereq_ms", "learner_state_ms", "reference_chars"):
        lines.append(f"{key:<22}{report[key]}")
    lines.append(f"{'prereq_reasons':<22}{report['prereq_reasons']}")
    return "\n".join(lines)


def load_rows(since: datetime) -> list[dict[str, Any]]:
    from pymongo import MongoClient

    client = MongoClient(os.environ.get("MONGODB_URI", "mongodb://mongodb:27017"), serverSelectionTimeoutMS=10000)
    db = client[os.environ.get("MONGODB_DATABASE", "lexilingo")]
    return list(db["tracecag_turn_metrics"].find({"ts": {"$gte": since}}, {"_id": 0}))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, help="ISO date or datetime (UTC)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    since = datetime.fromisoformat(args.since)
    report = aggregate(load_rows(since if since.tzinfo else since.replace(tzinfo=UTC)))
    print(json.dumps(report, indent=2) if args.json else render(report))


if __name__ == "__main__":
    main()
