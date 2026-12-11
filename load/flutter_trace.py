"""The request chains the Flutter web app sends, with its duplicates, so server load matches what a
real session costs. Paths come from flutter-app/lib (api_client callers); the duplicated calls are
the ones the Codex review of the app found (weekly x3, level-full x2-3, streak x2-3, enrolled x2).
Update this file from a fresh browser HAR whenever the app's fan-out changes.
"""

from __future__ import annotations

import gevent

from common import API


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

# After a lesson the app refreshes progress providers (ProgressRefreshCoordinator).
REFRESH_AFTER_LESSON = [
    ("GET", f"{API}/progress/streak", "refresh /progress/streak"),
    ("GET", f"{API}/progress/weekly", "refresh /progress/weekly"),
    ("GET", f"{API}/users/me/level-full", "refresh /users/me/level-full"),
    ("GET", f"{API}/challenges/daily", "refresh /challenges/daily"),
    ("GET", f"{API}/courses/enrolled", "refresh /courses/enrolled"),
    ("GET", f"{API}/progress/me", "refresh /progress/me"),
]


def open_app(user) -> None:
    """Cold start: device registration, profile, bootstrap fan-out, then Home."""
    user.call("POST", f"{API}/devices", "start POST /devices",
              json={"device_id": f"perf-{user.user_id[:12]}", "device_type": "web", "device_name": "load-test"})
    user.call("GET", f"{API}/users/me", "start /users/me")
    _fan_out(user, BOOTSTRAP)
    open_home(user)


def open_home(user) -> None:
    _fan_out(user, HOME_FIRST)
    _fan_out(user, HOME_SECOND)


def refresh_after_lesson(user) -> None:
    _fan_out(user, REFRESH_AFTER_LESSON)
