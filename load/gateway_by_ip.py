"""Per-client-IP view of one load run, read from the gateway's JSON access log (stdin).

  ssh ovh-vps 'sudo lxc exec lexilingo -- docker exec lexilingo-gateway tail -n 600000 /var/log/nginx/access.log' \
    | python load/gateway_by_ip.py --run prod1211-300 [--markdown out/gateway_by_ip.md]

Locust's own stats cannot tell a server 503 from the gateway's per-IP connection limit, and cannot show how many
client addresses the gateway saw. This can: a run counts as multi-IP only if this table says so.
Lines are selected by the `perf-<run>-` prefix Locust puts in X-Request-ID (the log keeps it as `trace_id`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


def summarise(lines, run_id: str) -> dict[str, dict]:
    prefix = f"perf-{run_id}-"
    ips: dict[str, dict] = defaultdict(lambda: {"requests": 0, "s2xx": 0, "s4xx": 0, "s429": 0, "s5xx": 0, "s503_no_upstream": 0, "times": []})
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not str(d.get("trace_id", "")).startswith(prefix):
            continue
        row = ips[d.get("remote_addr", "?")]
        status = int(d.get("status") or 0)
        row["requests"] += 1
        if status == 429:
            row["s429"] += 1
        if 200 <= status < 400:
            row["s2xx"] += 1
        elif 400 <= status < 500:
            row["s4xx"] += 1
        elif status >= 500:
            row["s5xx"] += 1
            # 503 with no upstream time is nginx refusing the request (limit_conn), not the app failing
            if status == 503 and d.get("upstream_time") in ("-", "", None):
                row["s503_no_upstream"] += 1
        try:
            row["times"].append(float(d.get("request_time", 0)))
        except (TypeError, ValueError):
            pass
    return dict(ips)


def render(ips: dict[str, dict]) -> str:
    total = sum(r["requests"] for r in ips.values())
    lines = [
        f"Gateway saw **{len(ips)} client IP(s)** and {total} requests for this run.",
        "",
        "| Client IP | Requests | Share | 2xx/3xx | 4xx | of which 429 | 5xx | of which gateway-refused 503 | p95 s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for ip, r in sorted(ips.items(), key=lambda kv: -kv[1]["requests"]):
        share = r["requests"] / total if total else 0
        lines.append(
            f"| {ip} | {r['requests']} | {share:.0%} | {r['s2xx']} | {r['s4xx']} | {r['s429']} | {r['s5xx']} | "
            f"{r['s503_no_upstream']} | {_p95(r['times']):.2f} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--markdown")
    args = ap.parse_args()
    text = render(summarise(sys.stdin, args.run))
    print(text)
    if args.markdown:
        with open(args.markdown, "w") as f:
            f.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
