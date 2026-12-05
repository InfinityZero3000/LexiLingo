"""Turn Locust's --csv output into a pass/fail SLO report.

  python load/report.py out/run_stats.csv [--markdown out/report.md]

Exit code 1 when any SLO is breached. Thresholds are proposals for 100-200 concurrent learners;
edit SLO below when the owner agrees different ones.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass

SLO = {
    "error_share": 0.01,
    "read_p95_ms": 1500,
    "write_p95_ms": 2500,
    "chat_first_chunk_p95_ms": 4000,
}
WRITE_MARKERS = ("POST ", "PUT ", "DELETE ")


@dataclass
class Row:
    name: str
    kind: str
    requests: int
    failures: int
    p50: float
    p95: float
    p99: float
    rps: float


def read_rows(path: str) -> list[Row]:
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append(Row(
                name=r["Name"], kind=r.get("Type", ""), requests=int(r["Request Count"]), failures=int(r["Failure Count"]),
                p50=float(r["50%"] or 0), p95=float(r["95%"] or 0), p99=float(r["99%"] or 0),
                rps=float(r["Requests/s"] or 0),
            ))
    return rows


def evaluate(rows: list[Row]) -> tuple[list[tuple[str, str, bool]], list[Row]]:
    total = next((r for r in rows if r.name == "Aggregated"), None)
    detail = [r for r in rows if r.name != "Aggregated"]
    checks: list[tuple[str, str, bool]] = []
    if total and total.requests:
        share = total.failures / total.requests
        checks.append(("error share", f"{share:.2%} (limit {SLO['error_share']:.0%})", share <= SLO["error_share"]))
    broken = [r for r in detail if r.kind == "INTEGRITY" and r.failures]
    checks.append(("data integrity", f"{sum(r.failures for r in broken)} violations" + (": " + "; ".join(r.name for r in broken) if broken else ""), not broken))
    for r in detail:
        if r.name.startswith("chat first chunk"):
            checks.append((r.name, f"p95 {r.p95:.0f} ms (limit {SLO['chat_first_chunk_p95_ms']})", r.p95 <= SLO["chat_first_chunk_p95_ms"]))
            continue
        if r.kind == "INTEGRITY" or r.requests < 20:
            continue
        limit = SLO["write_p95_ms"] if r.name.startswith(WRITE_MARKERS) else SLO["read_p95_ms"]
        checks.append((r.name, f"p95 {r.p95:.0f} ms (limit {limit})", r.p95 <= limit))
    return checks, detail


def render(checks, detail) -> str:
    lines = ["| Check | Result | Status |", "|---|---|---|"]
    lines += [f"| {n} | {v} | {'PASS' if ok else 'FAIL'} |" for n, v, ok in checks]
    lines += ["", "| Request | Count | Fail | p50 | p95 | p99 | req/s |", "|---|---:|---:|---:|---:|---:|---:|"]
    lines += [f"| {r.name} | {r.requests} | {r.failures} | {r.p50:.0f} | {r.p95:.0f} | {r.p99:.0f} | {r.rps:.1f} |"
              for r in sorted(detail, key=lambda x: -x.requests)]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stats_csv")
    ap.add_argument("--markdown")
    args = ap.parse_args()
    checks, detail = evaluate(read_rows(args.stats_csv))
    text = render(checks, detail)
    print(text)
    if args.markdown:
        open(args.markdown, "w").write(text + "\n")
    return 0 if all(ok for _, _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
