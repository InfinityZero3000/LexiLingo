import csv
import subprocess
import sys
from pathlib import Path

LOAD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LOAD))
import report  # noqa: E402

HEADER = ["Type", "Name", "Request Count", "Failure Count", "50%", "95%", "99%", "Requests/s"]


def write(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)


def row(kind, name, n, fail, p50, p95, p99=0, rps=1.0):
    return [kind, name, n, fail, p50, p95, p99 or p95, rps]


def evaluate(tmp_path, rows):
    p = tmp_path / "stats.csv"
    write(p, rows)
    return dict((n, ok) for n, _, ok in report.evaluate(report.read_rows(str(p)))[0])


def test_healthy_run_passes(tmp_path):
    out = evaluate(tmp_path, [
        row("GET", "GET /courses", 500, 0, 100, 400),
        row("POST", "POST /attempt/answer", 300, 1, 200, 900),
        row("SSE", "chat first chunk", 50, 0, 800, 2500),
        row("", "Aggregated", 850, 1, 150, 900),
    ])
    assert all(out.values())


def test_slow_read_and_slow_chat_fail(tmp_path):
    out = evaluate(tmp_path, [
        row("GET", "GET /courses", 500, 0, 900, 2000),
        row("SSE", "chat first chunk", 50, 0, 3000, 6000),
        row("", "Aggregated", 550, 0, 1000, 2000),
    ])
    assert out["GET /courses"] is False and out["chat first chunk"] is False


def test_error_share_over_one_percent_fails(tmp_path):
    assert evaluate(tmp_path, [row("", "Aggregated", 1000, 20, 100, 300)])["error share"] is False


def test_any_integrity_violation_fails_even_when_errors_are_rare(tmp_path):
    out = evaluate(tmp_path, [
        row("GET", "GET /courses", 5000, 0, 100, 300),
        row("INTEGRITY", "replayed complete changed total_xp", 0, 1, 0, 0),
        row("", "Aggregated", 5000, 1, 100, 300),
    ])
    assert out["data integrity"] is False


def test_cli_exit_code(tmp_path):
    p = tmp_path / "s.csv"
    write(p, [row("", "Aggregated", 100, 50, 100, 300)])
    r = subprocess.run([sys.executable, str(LOAD / "report.py"), str(p)], capture_output=True, text=True)
    assert r.returncode == 1 and "FAIL" in r.stdout
