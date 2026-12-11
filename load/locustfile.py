"""Realistic learner load for LexiLingo. See load/README.md.

  locust -f load/locustfile.py --headless -u 100 -r 2 -t 30m --host https://<target> \
    --tokens-file <secure>/tokens.jsonl --answers-file <secure>/answers.json --csv out/run

Cohorts (weights follow the plan: browse 45, lesson 35, chat 15; voice is not generated yet).
Every request carries X-Request-ID `perf-<run>-<user>-<n>`. An abort guard stops the run when the
error share stays above 5% for two minutes, so an unattended run cannot keep hurting the target.
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

import gevent
from locust import LoadTestShape, between, events, task

sys.path.insert(0, str(Path(__file__).parent))
from common import API, Learner, items_of, think  # noqa: E402
from flutter_trace import (  # noqa: E402
    open_app, open_home, open_library, open_profile, refresh_after_lesson, send_browse_events,
)

_ANSWERS: dict[str, str] = {}
CORRECT_RATE = float(os.environ.get("LOAD_CORRECT_RATE", "0.7"))
ABORT_ERROR_SHARE = float(os.environ.get("LOAD_ABORT_ERROR_SHARE", "0.05"))
ABORT_WINDOW_S = int(os.environ.get("LOAD_ABORT_WINDOW_S", "120"))
DOUBLE_COMPLETE_RATE = 0.05
STALL_TOLERANCE_S = float(os.environ.get("LOAD_STALL_TOLERANCE_S", "30"))
# Chat spends the real LLM quota (Groq tokens/day), so it can be turned down without touching the rest.
CHAT_WEIGHT = int(os.environ.get("LOAD_CHAT_WEIGHT", "15"))


@events.init_command_line_parser.add_listener
def _more_args(parser):
    parser.add_argument("--answers-file", default="", help="JSON {lesson_id:exercise_id: correct_answer} from load/export_answers.sh")


@events.test_start.add_listener
def _start(environment, **_):
    path = environment.parsed_options.answers_file
    if path:
        _ANSWERS.update(json.loads(Path(path).read_text()))
    else:
        print("WARNING: no --answers-file, answers are guesses (about 25% correct)", file=sys.stderr)
    gevent.spawn(_abort_guard, environment)


def stalled(prev_wall: float, now_wall: float, interval: float, tolerance: float) -> bool:
    """True when a loop that should tick every `interval` s was away much longer: the generator was
    suspended (laptop sleep, SIGSTOP) or starved. Its timings and stage lengths cannot be trusted."""
    return now_wall - prev_wall > interval + tolerance


def _abort_guard(environment) -> None:
    """Quit when 5xx/timeouts (429 and 409 are reported separately) stay high for the window, or when
    the generator itself stalled: on 2026-12-11 a sleeping Mac froze Locust for minutes, the stages
    overran 3x and the wake-up burst looked like a server failure."""
    bad_since = None
    last = (0, 0)
    tick = time.time()
    while True:
        gevent.sleep(10)
        now = time.time()
        if stalled(tick, now, 10, STALL_TOLERANCE_S):
            print(f"ABORT: generator stalled for {now - tick:.0f}s (sleep or CPU starvation); run is invalid", file=sys.stderr)
            environment.process_exit_code = 4
            environment.runner.quit()
            return
        tick = now
        total = environment.stats.total
        done, failed = total.num_requests, total.num_failures
        d_req, d_fail = done - last[0], failed - last[1]
        last = (done, failed)
        if d_req >= 20 and d_fail / d_req > ABORT_ERROR_SHARE:
            bad_since = bad_since or time.time()
            if time.time() - bad_since >= ABORT_WINDOW_S:
                print(f"ABORT: error share above {ABORT_ERROR_SHARE:.0%} for {ABORT_WINDOW_S}s", file=sys.stderr)
                environment.process_exit_code = 3
                environment.runner.quit()
                return
        else:
            bad_since = None


class BrowseUser(Learner):
    weight = 45
    wait_time = between(1, 2)

    def on_start(self):
        super().on_start()
        open_app(self)

    @task(4)
    def home(self):
        think(8, 25)
        open_home(self)

    @task(2)
    def roadmap(self):
        think(5, 15)
        body = self.call("GET", f"{API}/courses?page=1&page_size=20", "GET /courses")
        cid = next((c.get("id") for c in items_of(body)), None)
        if cid:
            self.call("GET", f"{API}/learning/courses/{cid}/roadmap", "GET /roadmap")

    @task(1)
    def profile(self):
        think(5, 20)
        me = self.call("GET", f"{API}/users/me", "GET /users/me")
        _check_identity(self, me)
        open_profile(self)

    @task(1)
    def library(self):
        think(5, 20)
        open_library(self)
        send_browse_events(self)


class LessonUser(Learner):
    weight = 35
    wait_time = between(1, 2)

    def on_start(self):
        super().on_start()
        open_app(self)

    @task
    def do_lesson(self):
        think(10, 40)
        courses = self.call("GET", f"{API}/courses/enrolled", "GET /courses/enrolled")
        cid = next((c.get("id") or c.get("course_id") for c in items_of(courses)), None)
        if not cid:
            body = self.call("GET", f"{API}/courses?page=1&page_size=5", "GET /courses")
            cid = next((c.get("id") for c in items_of(body)), None)
        road = cid and self.call("GET", f"{API}/learning/courses/{cid}/roadmap", "GET /roadmap")
        lesson_id = self._first_lesson((road or {}).get("data", road))
        if not lesson_id:
            return
        content = self.call("GET", f"{API}/learning/lessons/{lesson_id}/content", "GET /lesson/content")
        start = self.call("POST", f"{API}/learning/lessons/{lesson_id}/start", "POST /lesson/start")
        attempt = ((start or {}).get("data") or {}).get("attempt_id")
        if not attempt:
            return
        xp_before = _total_xp(self)
        for ex in (((content or {}).get("data") or {}).get("exercises") or [])[:10]:
            think(4, 14)
            reply = self.call(
                "POST", f"{API}/learning/attempts/{attempt}/answer", "POST /attempt/answer",
                json={
                    "question_id": str(ex.get("id")),
                    "question_type": ex.get("type") or ex.get("ui_type") or "multiple_choice",
                    "user_answer": self._answer(lesson_id, ex),
                    "time_spent_ms": random.randint(2500, 9000),
                },
            )
            lives = ((reply or {}).get("data") or {}).get("lives_remaining")
            if reply is None or (lives is not None and lives <= 0):
                break
        self.call("POST", f"{API}/learning/attempts/{attempt}/complete", "POST /attempt/complete")
        xp_after = _total_xp(self)
        if random.random() < DOUBLE_COMPLETE_RATE:
            self.call("POST", f"{API}/learning/attempts/{attempt}/complete", "POST /attempt/complete (replay)")
            _expect_equal(self, "replayed complete changed total_xp", xp_after, _total_xp(self))
        if xp_before is not None and xp_after is not None and xp_after < xp_before:
            _integrity_fail(self, f"total_xp went down {xp_before} -> {xp_after}")
        refresh_after_lesson(self)

    def _answer(self, lesson_id: str, ex: dict) -> str:
        key = _ANSWERS.get(f"{lesson_id}:{ex.get('id')}")
        options = ex.get("options") or []
        if key is None:
            return options[0] if options else "x"
        if random.random() < CORRECT_RATE:
            return key
        wrong = [o for o in options if o != key]
        return wrong[0] if wrong else "x"

    @staticmethod
    def _first_lesson(road):
        lessons = [
            les for unit in (road or {}).get("units", []) for les in unit.get("lessons", [])
            if les.get("lesson_id") and not les.get("is_locked")
        ]
        lessons.sort(key=lambda x: not x.get("is_current"))
        return lessons[0]["lesson_id"] if lessons else None


class ChatUser(Learner):
    weight = CHAT_WEIGHT
    wait_time = between(1, 2)
    PROMPTS = [
        "How do I use the present perfect?", "Can you correct: I goed to school yesterday",
        "Explain the difference between since and for", "Give me a sentence with 'although'",
        "What does 'break the ice' mean?", "Help me practise ordering food in English",
    ]

    def on_start(self):
        super().on_start()
        open_app(self)
        self.session_id = None

    @task
    def chat(self):
        think(15, 60)
        started = time.perf_counter()
        first_chunk = None
        error = None
        self.seq += 1
        payload = {"user_id": self.user_id, "message": random.choice(self.PROMPTS), "enable_tts": False,
                   "learner_level": "B1", "native_language": "vi"}
        if self.session_id:
            payload["session_id"] = self.session_id
        with self.client.post(
            f"{API}/lexi/stream", json=payload, stream=True, name="POST /lexi/stream", catch_response=True,
            headers={"X-Request-ID": f"perf-chat-{self.user_id[:8]}-{self.seq}", "Accept": "text/event-stream"},
            timeout=90,
        ) as r:
            if r.status_code != 200:
                r.failure(f"HTTP {r.status_code}")
                return
            event = None
            for raw in r.iter_lines(decode_unicode=True):
                if raw and raw.startswith("event:"):
                    event = raw[6:].strip()
                elif raw and raw.startswith("data:"):
                    if event == "chunk" and first_chunk is None:
                        first_chunk = time.perf_counter() - started
                    elif event == "error":
                        error = raw[5:].strip()[:120]
                    elif event == "done":
                        try:
                            self.session_id = json.loads(raw[5:]).get("session_id") or self.session_id
                        except ValueError:
                            pass
            if error:
                r.failure(f"sse error: {error}")
        events.request.fire(
            request_type="SSE", name="chat first chunk", response_time=(first_chunk or 0) * 1000,
            response_length=0, exception=None if first_chunk else RuntimeError("no chunk"), context={},
        )


def _total_xp(user) -> int | None:
    me = user.call("GET", f"{API}/users/me", "GET /users/me")
    return ((me or {}).get("data") or me or {}).get("total_xp") if me else None


def _check_identity(user, me) -> None:
    data = ((me or {}).get("data") or me or {}) if me else {}
    if data.get("id") and str(data["id"]) != str(user.user_id):
        _integrity_fail(user, f"GET /users/me returned {data['id']} for token of {user.user_id}")


def _expect_equal(user, what: str, a, b) -> None:
    if a is not None and b is not None and a != b:
        _integrity_fail(user, f"{what}: {a} -> {b}")


def _integrity_fail(user, message: str) -> None:
    events.request.fire(request_type="INTEGRITY", name=message.split(":")[0][:60], response_time=0,
                        response_length=0, exception=RuntimeError(message), context={})


def _stages() -> list[tuple[int, int]]:
    """LOAD_STAGES="25:180,50:180,75:180,100:180" = hold 25 users 180 s, then 50 for 180 s, ..."""
    raw = os.environ.get("LOAD_STAGES", "")
    return [(int(a), int(b)) for a, b in (x.split(":") for x in raw.split(",") if x)]


if _stages():

    class StagedShape(LoadTestShape):
        def tick(self):
            elapsed = self.get_run_time()
            end = 0
            for users, seconds in _stages():
                end += seconds
                if elapsed < end:
                    return users, max(1, users // 10)
            return None
