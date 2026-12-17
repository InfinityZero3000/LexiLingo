import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gateway_by_ip as g  # noqa: E402


def line(ip, status, trace="perf-r1-abcd1234-1", up="0.010", t=0.1):
    return json.dumps({"remote_addr": ip, "status": status, "trace_id": trace, "upstream_time": up, "request_time": t})


def test_counts_per_ip_and_ignores_other_runs_and_real_users():
    rows = [line("1.1.1.1", 200), line("1.1.1.1", 200), line("2.2.2.2", 200), line("3.3.3.3", 200, trace="perf-r2-x-1"),
            line("4.4.4.4", 200, trace="")]
    out = g.summarise(rows, "r1")
    assert set(out) == {"1.1.1.1", "2.2.2.2"}
    assert out["1.1.1.1"]["requests"] == 2


def test_gateway_refused_503_is_separated_from_app_5xx():
    out = g.summarise([line("1.1.1.1", 503, up="-"), line("1.1.1.1", 503, up="0.500"), line("1.1.1.1", 429)], "r1")["1.1.1.1"]
    assert out["s5xx"] == 2 and out["s503_no_upstream"] == 1 and out["s429"] == 1 and out["s4xx"] == 1


def test_garbage_lines_are_skipped_and_render_names_the_ip_count():
    out = g.summarise(["not json", line("1.1.1.1", 200)], "r1")
    text = g.render(out)
    assert "1 client IP(s)" in text and "1.1.1.1" in text
