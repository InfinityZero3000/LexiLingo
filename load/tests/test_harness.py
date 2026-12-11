import os
import sys
from pathlib import Path

LOAD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LOAD))
os.environ.setdefault("LOAD_RUN_ID", "t")


def test_egress_round_robin_spreads_users_over_every_path():
    from common import egress_for

    paths = ["direct", "socks5h://127.0.0.1:40000", "socks5h://127.0.0.1:40001"]
    assigned = [egress_for(i, paths) for i in range(300)]
    assert {p: assigned.count(p) for p in paths} == {p: 100 for p in paths}


def test_default_egress_is_direct(monkeypatch):
    from common import egress_list

    monkeypatch.delenv("LOAD_EGRESS", raising=False)
    assert egress_list() == ["direct"]


def test_stall_detection_flags_a_suspended_generator_only():
    from locustfile import stalled

    assert not stalled(100.0, 110.4, 10, 30)
    assert stalled(100.0, 520.0, 10, 30)


def test_every_traced_request_is_an_api_v1_call_with_a_unique_name():
    import flutter_trace as t

    chains = [t.BOOTSTRAP, t.HOME_FIRST, t.HOME_SECOND, t.REFRESH_AFTER_LESSON, t.PROFILE, t.LIBRARY, t.START_EXTRA]
    calls = [c for chain in chains for c in chain]
    assert all(p.startswith("/api/v1/") for _, p, _ in calls)
    names = [n for _, _, n in calls]
    dupes = {n for n in names if names.count(n) > 1}
    # the app really does send weekly/streak/level-full more than once, so those carry #2/#3 or a prefix
    assert not dupes, dupes
