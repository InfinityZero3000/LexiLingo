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


class _Recorder:
    user_id = "0" * 32

    def __init__(self) -> None:
        self.paths: list[str] = []

    def call(self, method, path, name, **_) -> None:
        self.paths.append(path)


def test_the_current_trace_never_asks_again_for_what_the_bundle_answered(monkeypatch):
    import flutter_trace as t

    monkeypatch.setattr(t, "LEGACY", False)
    for chain in (t.open_app, t.open_home, t.open_profile, t.refresh_after_lesson):
        user = _Recorder()
        chain(user)
        assert user.paths.count(f"{t.API}/users/me/bootstrap") == 1, chain.__name__
        assert not t.BUNDLED_PATHS & set(user.paths), chain.__name__


def test_the_legacy_trace_keeps_the_requests_of_the_earlier_runs(monkeypatch):
    import flutter_trace as t

    monkeypatch.setattr(t, "LEGACY", True)
    user = _Recorder()
    t.open_app(user)
    assert len(user.paths) == 19
    assert user.paths.count(f"{t.API}/progress/weekly") == 3
