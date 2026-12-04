"""Mixed learner load: browse (90 VU) and lesson (70 VU) flows, no AI routes.

Run: locust -f locustfile_mixed_learning.py --headless -u 200 -r 5 -t 35m \
  --host https://<target> --tokens-file /secure/path/tokens.jsonl --csv out/run1
Weights follow the plan (90:70). Each VU keeps its own token; 429s are reported
under their own request name so rate limiting is never mixed into 5xx.
"""

from __future__ import annotations

import json
import stat
import threading
from pathlib import Path

from locust import HttpUser, between, events, task

API = "/api/v1"
_TOKENS: list[str] = []
_LOCK = threading.Lock()
_NEXT = 0


@events.init_command_line_parser.add_listener
def _add_args(parser):
    parser.add_argument("--tokens-file", default="", help="JSONL with a token per line")


@events.test_start.add_listener
def _load(environment, **_):
    path = environment.parsed_options.tokens_file
    if not path:
        raise ValueError("--tokens-file is required")
    if stat.S_IMODE(Path(path).stat().st_mode) & 0o077:
        raise PermissionError("tokens file must not be group/other accessible")
    tokens = [json.loads(x)["token"] for x in Path(path).read_text().splitlines() if x.strip()]
    if len(set(tokens)) != len(tokens):
        raise ValueError("duplicate tokens")
    _TOKENS[:] = tokens


class _Learner(HttpUser):
    abstract = True

    def on_start(self):
        global _NEXT
        with _LOCK:
            if _NEXT >= len(_TOKENS):
                raise RuntimeError("fewer tokens than users")
            token = _TOKENS[_NEXT]
            _NEXT += 1
        self.client.headers["Authorization"] = f"Bearer {token}"

    def call(self, method: str, path: str, name: str, **kw):
        with self.client.request(method, path, name=name, catch_response=True, **kw) as r:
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


def _items(body):
    data = (body or {}).get("data", body) or []
    return data.get("items", data) if isinstance(data, dict) else data


class BrowseUser(_Learner):
    weight = 90
    wait_time = between(3, 10)

    @task(3)
    def courses(self):
        body = self.call("GET", f"{API}/courses?page=1&page_size=20", "GET /courses")
        self.course_id = next((c.get("id") for c in _items(body)), None)

    @task(2)
    def enrolled(self):
        self.call("GET", f"{API}/courses/enrolled", "GET /courses/enrolled")

    @task(2)
    def roadmap(self):
        cid = getattr(self, "course_id", None)
        if cid:
            self.call("GET", f"{API}/learning/courses/{cid}/roadmap", "GET /roadmap")

    @task(3)
    def progress(self):
        self.call("GET", f"{API}/progress/me", "GET /progress/me")
        self.call("GET", f"{API}/progress/streak", "GET /progress/streak")


class LessonUser(_Learner):
    weight = 70
    wait_time = between(5, 15)

    @task
    def lesson(self):
        courses = self.call("GET", f"{API}/courses?page=1&page_size=5", "GET /courses")
        cid = next((c.get("id") for c in _items(courses)), None)
        road = cid and self.call("GET", f"{API}/learning/courses/{cid}/roadmap", "GET /roadmap")
        lesson_id = self._first_lesson((road or {}).get("data", road))
        if not lesson_id:
            return
        content = self.call("GET", f"{API}/learning/lessons/{lesson_id}/content", "GET /lesson/content")
        start = self.call("POST", f"{API}/learning/lessons/{lesson_id}/start", "POST /lesson/start")
        attempt = ((start or {}).get("data") or {}).get("attempt_id")
        if not attempt:
            return
        exercises = (((content or {}).get("data") or {}).get("exercises") or [])[:8]
        for ex in exercises:
            self.wait_time_think()
            opts = ex.get("options") or []
            reply = self.call(
                "POST", f"{API}/learning/attempts/{attempt}/answer", "POST /attempt/answer",
                json={
                    "question_id": str(ex.get("id")),
                    "question_type": ex.get("type") or ex.get("ui_type") or "multiple_choice",
                    "user_answer": opts[0] if opts else "x",
                    "time_spent_ms": 4000,
                },
            )
            lives = ((reply or {}).get("data") or {}).get("lives_remaining")
            if reply is None or (lives is not None and lives <= 0):
                break
        self.call("POST", f"{API}/learning/attempts/{attempt}/complete", "POST /attempt/complete")
        self.call("GET", f"{API}/progress/me", "GET /progress/me")

    def wait_time_think(self):
        import gevent, random
        gevent.sleep(random.uniform(5, 15))

    @staticmethod
    def _first_lesson(road):
        lessons = [
            les
            for unit in (road or {}).get("units", [])
            for les in unit.get("lessons", [])
            if les.get("lesson_id") and not les.get("is_locked")
        ]
        lessons.sort(key=lambda x: not x.get("is_current"))
        return lessons[0]["lesson_id"] if lessons else None
