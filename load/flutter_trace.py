"""The request chains the Flutter web app sends, so server load matches what a real session costs.

LOAD_TRACE=current (default): the app since `/users/me/bootstrap`. One bundle carries nine reads and
the app serves them from it (`ApiClient.primeBootstrap`), so only the rest is sent beside it. Checked
against 174 app opens in the gateway log of 2026-12-13..27.
LOAD_TRACE=legacy: the trace of the runs up to 2026-12-12, which sent every read separately as well,
with duplicates (weekly x3, level-full x2-3, streak x2-3, enrolled x2). Only for comparing with them.
Update this file from the gateway log or a fresh browser HAR whenever the app's fan-out changes.
"""

from __future__ import annotations

import os
import random
import uuid
from datetime import datetime, timezone

import gevent

from common import API

LEGACY = os.environ.get("LOAD_TRACE", "current") == "legacy"


def _fan_out(user, calls) -> None:
    """Like Dart's Future.wait: all requests start together, we wait for the slowest."""
    jobs = [gevent.spawn(user.call, m, p, n) for m, p, n in calls]
    gevent.joinall(jobs, timeout=30)


BOOTSTRAP = [
    ("GET", f"{API}/progress/streak", "bootstrap /progress/streak"),
    ("GET", f"{API}/users/me/level-full", "bootstrap /users/me/level-full"),
    ("GET", f"{API}/progress/weekly", "bootstrap /progress/weekly"),
    ("GET", f"{API}/challenges/daily", "bootstrap /challenges/daily"),
    ("GET", f"{API}/notifications", "bootstrap /notifications"),
]

HOME_FIRST = [
    ("GET", f"{API}/courses?page=1&page_size=20", "home /courses"),
    ("GET", f"{API}/courses/enrolled", "home /courses/enrolled"),
    ("GET", f"{API}/progress/weekly", "home /progress/weekly"),
    ("GET", f"{API}/vocabulary/word-of-day", "home /vocabulary/word-of-day"),
]

HOME_SECOND = [
    ("GET", f"{API}/users/me/level-full", "home /users/me/level-full"),
    ("GET", f"{API}/banners/active?position=hero", "home /banners/active"),
    ("GET", f"{API}/progress/streak", "home /progress/streak"),
    ("GET", f"{API}/progress/weekly", "home /progress/weekly#2"),
    # TodayPlanPage's "Recommended for you" (recommendations_remote_datasource.dart). It was missing, so
    # no load run ever exercised the backend -> ai-service rank path that the 2026-12-10 memory fix is about.
    ("GET", f"{API}/recommendations?surface=home&limit=10", "home /recommendations"),
]

# Profile / progress / rewards tabs. Every path below is one the real app sent in the gateway log
# (2026-12-06..11, 69k requests from 164 IPs); the suite used to cover ~61% of that traffic by count.
PROFILE = [
    ("GET", f"{API}/gamification/wallet", "profile /gamification/wallet"),
    ("GET", f"{API}/gamification/inventory", "profile /gamification/inventory"),
    ("GET", f"{API}/gamification/leaderboard/me", "profile /gamification/leaderboard/me"),
    ("GET", f"{API}/gamification/achievements/recent?limit=10", "profile /achievements/recent"),
    ("GET", f"{API}/vocabulary/stats", "profile /vocabulary/stats"),
    ("GET", f"{API}/proficiency/profile", "profile /proficiency/profile"),
    ("GET", f"{API}/xp/profile", "profile /xp/profile"),
    ("GET", f"{API}/users/me/stats", "profile /users/me/stats"),
    ("GET", f"{API}/users/me/weekly-activity", "profile /users/me/weekly-activity"),
    ("GET", f"{API}/progress/me", "profile /progress/me"),
]

# Library tab: vocabulary, books, podcasts, news.
LIBRARY = [
    ("GET", f"{API}/vocabulary/collection?limit=100", "library /vocabulary/collection"),
    ("GET", f"{API}/vocabulary/decks", "library /vocabulary/decks"),
    ("GET", f"{API}/books/recommended?level=A2", "library /books/recommended"),
    ("GET", f"{API}/podcasts/curated", "library /podcasts/curated"),
    ("GET", f"{API}/news/categories", "library /news/categories"),
]

# Sent once per app start next to the bootstrap fan-out.
START_EXTRA = [
    ("GET", f"{API}/users/me/bootstrap", "start /users/me/bootstrap"),
    ("GET", f"{API}/users/me/reminder-preferences", "start /reminder-preferences"),
    ("GET", f"{API}/learning-eval/status", "start /learning-eval/status"),
]

# After a lesson the app refreshes progress providers (ProgressRefreshCoordinator).
REFRESH_AFTER_LESSON = [
    ("GET", f"{API}/progress/streak", "refresh /progress/streak"),
    ("GET", f"{API}/progress/weekly", "refresh /progress/weekly"),
    ("GET", f"{API}/users/me/level-full", "refresh /users/me/level-full"),
    ("GET", f"{API}/challenges/daily", "refresh /challenges/daily"),
    ("GET", f"{API}/courses/enrolled", "refresh /courses/enrolled"),
    ("GET", f"{API}/progress/me", "refresh /progress/me"),
]


BUNDLE = ("GET", f"{API}/users/me/bootstrap")

# What the app sends beside the bundle. `/courses/enrolled` still shows up in 70% of app opens.
START_BESIDE_BUNDLE = [
    ("GET", f"{API}/notifications", "start /notifications"),
    ("GET", f"{API}/gamification/inventory", "start /gamification/inventory"),
    ("GET", f"{API}/gamification/leaderboard/me", "start /gamification/leaderboard/me"),
    ("GET", f"{API}/users/me/reminder-preferences", "start /reminder-preferences"),
    ("GET", f"{API}/learning-eval/status", "start /learning-eval/status"),
]

HOME_AFTER_BUNDLE = [
    ("GET", f"{API}/courses?page=1&page_size=20", "home /courses"),
    ("GET", f"{API}/courses/enrolled?page=1&page_size=10", "home /courses/enrolled"),
    ("GET", f"{API}/vocabulary/word-of-day", "home /vocabulary/word-of-day"),
    ("GET", f"{API}/banners/active?position=hero", "home /banners/active"),
    ("GET", f"{API}/recommendations?surface=home&limit=10", "home /recommendations"),
]

BUNDLED_PATHS = {
    f"{API}{path}"
    for path in (
        "/users/me", "/users/me/level-full", "/progress/streak", "/progress/weekly", "/courses/enrolled",
        "/challenges/daily", "/gamification/wallet", "/xp/profile", "/proficiency/profile",
    )
}


def _with_bundle(user, name: str, calls) -> None:
    """The bundle first, then only the reads it does not answer."""
    user.call(*BUNDLE, f"{name} /users/me/bootstrap")
    _fan_out(user, [c for c in calls if c[1] not in BUNDLED_PATHS])


def open_app(user) -> None:
    """Cold start: device registration, profile, bootstrap fan-out, then Home."""
    user.call("POST", f"{API}/devices", "start POST /devices",
              json={"device_id": f"perf-{user.user_id[:12]}", "device_type": "web", "device_name": "load-test"})
    if not LEGACY:
        _fan_out(user, [(*BUNDLE, "start /users/me/bootstrap"), *START_BESIDE_BUNDLE])
        _fan_out(user, HOME_AFTER_BUNDLE)
        return
    user.call("GET", f"{API}/users/me", "start /users/me")
    _fan_out(user, BOOTSTRAP + START_EXTRA)
    open_home(user)


def open_home(user) -> None:
    if not LEGACY:
        _with_bundle(user, "home", HOME_AFTER_BUNDLE)
        return
    _fan_out(user, HOME_FIRST)
    _fan_out(user, HOME_SECOND)


def refresh_after_lesson(user) -> None:
    user.call("POST", f"{API}/progress/streak/update", "lesson POST /progress/streak/update")
    if not LEGACY:
        _with_bundle(user, "refresh", REFRESH_AFTER_LESSON)
        return
    _fan_out(user, REFRESH_AFTER_LESSON)


def open_profile(user) -> None:
    if not LEGACY:
        _with_bundle(user, "profile", PROFILE)
        return
    _fan_out(user, PROFILE)


def open_library(user) -> None:
    _fan_out(user, LIBRARY)


def send_browse_events(user) -> None:
    """The app batches product events (POST /analytics/events, 0.5% of real traffic). A
    content_interaction bumps the learner's interaction epoch, which drops the cached
    recommendations, so heavy browsing makes /recommendations miss like it does for real users."""
    now = datetime.now(timezone.utc).isoformat()
    events = [
        {"event_id": str(uuid.uuid4()), "event_name": "content_interaction", "source": "load_test",
         "client_timestamp": now, "properties": {"surface": "home", "action": "open", "dwell_ms": random.randint(800, 6000)}}
        for _ in range(random.randint(1, 3))
    ]
    user.call("POST", f"{API}/analytics/events", "events POST /analytics/events", json={"events": events})
