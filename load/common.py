"""Shared pieces of the load suite: token loading, a Learner base with request-id tagging."""

from __future__ import annotations

import json
import os
import random
import stat
import threading
import uuid
from pathlib import Path

import gevent
from locust import HttpUser, events

API = "/api/v1"
_TOKENS: list[dict] = []
_LOCK = threading.Lock()
_NEXT = 0
RUN_ID = os.environ.get("LOAD_RUN_ID", uuid.uuid4().hex[:8])
# 1.0 = the pace measured from real sessions; 0.5 = twice as busy (peak hour / stress).
THINK_SCALE = float(os.environ.get("LOAD_THINK_SCALE", "1"))


@events.init_command_line_parser.add_listener
def _add_args(parser):
    parser.add_argument("--tokens-file", default="", help="JSONL: one {user_id, token} per line")


@events.test_start.add_listener
def _load_tokens(environment, **_):
    path = environment.parsed_options.tokens_file
    if not path:
        raise ValueError("--tokens-file is required")
    if stat.S_IMODE(Path(path).stat().st_mode) & 0o077:
        raise PermissionError("tokens file must not be group/other accessible")
    rows = [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
    if len({r["token"] for r in rows}) != len(rows):
        raise ValueError("duplicate tokens")
    _TOKENS[:] = rows


def items_of(body):
    data = (body or {}).get("data", body) or []
    return data.get("items", data) if isinstance(data, dict) else data


def egress_list() -> list[str]:
    """LOAD_EGRESS="direct,socks5h://127.0.0.1:40000": each learner is pinned to one path, so the
    gateway sees several client IPs the way it sees real users instead of one busy address."""
    return [x.strip() for x in os.environ.get("LOAD_EGRESS", "direct").split(",") if x.strip()]


def egress_for(index: int, egresses: list[str]) -> str:
    return egresses[index % len(egresses)]


def think(low: float, high: float) -> None:
    """Human think time, log-normal-ish: most pauses short, a few long."""
    gevent.sleep(THINK_SCALE * min(high * 2, max(low, random.lognormvariate(0, 0.5) * (low + high) / 2)))


class Learner(HttpUser):
    abstract = True

    def on_start(self):
        global _NEXT
        with _LOCK:
            if _NEXT >= len(_TOKENS):
                raise RuntimeError("fewer tokens than users")
            row = _TOKENS[_NEXT]
            index = _NEXT
            _NEXT += 1
        self.user_id = row["user_id"]
        self.seq = 0
        self.client.headers["Authorization"] = f"Bearer {row['token']}"
        self.egress = egress_for(index, egress_list())
        if self.egress != "direct":
            self.client.proxies = {"http": self.egress, "https": self.egress}

    def call(self, method: str, path: str, name: str, **kw):
        """One request, tagged `X-Request-ID: perf-<run>-<user>-<n>` so client, gateway and backend logs join."""
        self.seq += 1
        headers = {"X-Request-ID": f"perf-{RUN_ID}-{self.user_id[:8]}-{self.seq}", **kw.pop("headers", {})}
        with self.client.request(method, path, name=name, headers=headers, catch_response=True, **kw) as r:
            if r.status_code == 0:
                r.failure(f"connection error: {getattr(r, 'error', None)!r}"[:200])
                return None
            if r.status_code == 429:
                r.failure("429 rate limited")
                return None
            if r.status_code >= 400:
                r.failure(f"HTTP {r.status_code}")
                return None
            try:
                return r.json()
            except ValueError:
                r.failure("not json")
                return None
