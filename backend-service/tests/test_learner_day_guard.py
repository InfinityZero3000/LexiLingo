"""The learner's day comes from one clock (`app/core/learner_time.py`).

Streak, daily quests, the daily reward and DailyActivity used to read the UTC date in
a dozen places; a Vietnamese learner's day then ended at 07:00. Anything that still takes
"today" from the server clock must say here why its day is meant to be UTC.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

LEAGUE = "league week: UTC by design (app/core/weeks.py), never a learner day"
CAP = "invisible cap or budget: a UTC day nobody sees, not a learner day"
OPS = "ops/analytics: a UTC day by API contract"
ADMIN_FILTER = "admin date filter, UTC by API contract"
LATER = "later (DEBT_REGISTER: word of the day / weekly summary on learner days)"

# path[::function] -> why its day is UTC on purpose.
ALLOWED: dict[str, str] = {
    "core/learner_time.py": "the one clock",
    "routes/public_stats.py::get_public_stats": OPS,
    "routes/analytics.py::get_dashboard_kpis": OPS,
    "routes/analytics.py::get_user_growth": OPS,
    "routes/analytics.py::get_engagement": OPS,
    "routes/analytics.py::get_activation_funnel": OPS,
    "routes/admin_courses.py::list_courses_admin": ADMIN_FILTER,
    "routes/admin_courses.py::list_vocabulary": ADMIN_FILTER,
    "routes/admin_gem_ledger.py::list_gem_grants": ADMIN_FILTER,
    "routes/user_management.py::list_users": ADMIN_FILTER,
    "routes/vocabulary.py::submit_review": CAP + " (30 paid first reviews a day)",
    "routes/vocabulary.py::get_word_of_day": LATER + "; public, one word per UTC day",
    "services/vocabulary_discovery.py::personalized_word_of_day": LATER,
    "services/nurture_service.py::_sent_today": OPS + " (send budget per UTC day)",
    "services/quota_manager.py::_utc_today": CAP + " (external API quota resets at UTC midnight)",
    "services/quota_manager.py::_redis_key": CAP + " (external API quota resets at UTC midnight)",
    "tasks/content_prefetch.py::prefetch_news": OPS + " (cache key)",
    "tasks/content_prefetch.py::prefetch_podcasts": OPS + " (cache key)",
    "tasks/content_prefetch.py::send_word_of_day_notification": LATER,
}

TODAY_NAMES = {"utc_today", "_utc_today", "today_utc"}


def _is_now_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"now", "utcnow"}
    )


def _is_midnight(node: ast.AST) -> bool:
    # time.min, or datetime.min.time()
    if isinstance(node, ast.Attribute) and node.attr == "min":
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "time"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "min"
    )


def server_day_reads(source: str) -> list[tuple[str, int, str]]:
    """(function, line, what) for every place that takes a day from the server clock."""
    tree = ast.parse(source)
    found: list[tuple[str, int, str]] = []

    def visit(node: ast.AST, func: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in TODAY_NAMES:
                found.append((node.name, node.lineno, f"def {node.name}"))
            func = node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            target = node.func.value
            if attr == "date" and _is_now_call(target):
                found.append((func, node.lineno, "now().date()"))
            elif attr == "today" and isinstance(target, ast.Name) and target.id == "date":
                found.append((func, node.lineno, "date.today()"))
            elif attr == "replace" and _is_now_call(target) and any(k.arg == "hour" for k in node.keywords):
                found.append((func, node.lineno, "now().replace(hour=...)"))
            elif (
                attr == "combine"
                and len(node.args) >= 2
                and _is_midnight(node.args[1])
                and any(k.arg == "tzinfo" for k in node.keywords)
            ):
                found.append((func, node.lineno, "datetime.combine(day, midnight, tzinfo=...)"))
        for child in ast.iter_child_nodes(node):
            visit(child, func)

    visit(tree, "")
    return found


def _scan() -> dict[str, list[tuple[str, int, str]]]:
    hits: dict[str, list[tuple[str, int, str]]] = {}
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        for func, line, what in server_day_reads(path.read_text(encoding="utf-8")):
            hits.setdefault(rel, []).append((func, line, what))
    return hits


def _allowed(rel: str, func: str) -> bool:
    return rel in ALLOWED or f"{rel}::{func}" in ALLOWED


def test_the_day_comes_from_the_learner_clock() -> None:
    problems = [
        f"app/{rel}:{line} {what} in {func or '<module>'}"
        for rel, rows in _scan().items()
        for func, line, what in rows
        if not _allowed(rel, func)
    ]
    assert not problems, (
        "A day read from the server clock. Use LearnerClock (app/core/learner_time.py: "
        "learner_clock(user).today / .bounds(day)), or allowlist it in ALLOWED with why it is UTC:\n"
        + "\n".join(problems)
    )


def test_no_stale_allowlist_entries() -> None:
    hits = _scan()
    used = {rel for rel in hits} | {f"{rel}::{func}" for rel, rows in hits.items() for func, _, _ in rows}
    stale = sorted(key for key in ALLOWED if key not in used)
    assert not stale, "Remove these ALLOWED entries, nothing there reads the server day any more:\n" + "\n".join(stale)


@pytest.mark.parametrize(
    "snippet",
    [
        "from datetime import datetime, timezone\ndef f():\n    return datetime.now(timezone.utc).date()\n",
        "from datetime import date\ndef f():\n    return date.today()\n",
        "from datetime import datetime, UTC\ndef f():\n    return datetime.now(UTC).replace(hour=0, minute=0)\n",
        "from datetime import datetime, time, UTC\ndef f(d):\n    return datetime.combine(d, time.min, tzinfo=UTC)\n",
        "from datetime import datetime, UTC\ndef f(d):\n    return datetime.combine(d, datetime.min.time(), tzinfo=UTC)\n",
        "def _utc_today():\n    return None\n",
    ],
)
def test_the_detector_sees_each_form(snippet: str) -> None:
    assert server_day_reads(snippet)


def test_a_planted_utc_today_in_streak_code_fails(tmp_path) -> None:
    source = (APP / "services/streak_service.py").read_text(encoding="utf-8")
    planted = source + "\n\ndef _today_for_streak():\n    return datetime.now(timezone.utc).date()\n"
    hits = [row for row in server_day_reads(planted) if not _allowed("services/streak_service.py", row[0])]
    assert hits and hits[0][2] == "now().date()"


def test_a_local_date_is_not_flagged() -> None:
    assert not server_day_reads("def f(clock):\n    return clock.today\n")


# DailyActivity is written by record_daily_activity and the two batch writers that cannot
# call it (achievement batches, reconciliation repairs), each on the learner's day.
DAILY_ACTIVITY_WRITERS = {
    "services/streak_service.py",
    "services/ranking_agent/apply.py",
    "services/reward_reconciliation.py",
}


def _writes_daily_activity(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", None))
        if name == "DailyActivity":
            return True
        if name in {"insert", "pg_insert", "update"} and any(
            getattr(arg, "id", None) == "DailyActivity" for arg in node.args
        ):
            return True
    return False


def test_daily_activity_rows_have_three_writers() -> None:
    writers = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if not path.relative_to(APP).as_posix().startswith("models/")
        and _writes_daily_activity(path.read_text(encoding="utf-8"))
    }
    assert writers <= DAILY_ACTIVITY_WRITERS, f"Write DailyActivity through record_daily_activity: {sorted(writers - DAILY_ACTIVITY_WRITERS)}"


def test_effective_streak_days_is_always_given_today() -> None:
    missing = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", None)) == "effective_streak_days"
                and not any(k.arg == "today" for k in node.keywords)
            ):
                missing.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert not missing, missing


def _imports_learner_time(node: ast.AST) -> bool:
    return any(
        isinstance(n, ast.ImportFrom) and n.module == "app.core.learner_time" for n in ast.walk(node)
    )


@pytest.mark.parametrize(
    "rel, func",
    [("routes/referral.py", None), ("services/gem_limits.py", None), ("routes/vocabulary.py", "submit_review")],
)
def test_invisible_caps_stay_on_utc(rel: str, func: str | None) -> None:
    tree = ast.parse((APP / rel).read_text(encoding="utf-8"))
    if func is None:
        assert not _imports_learner_time(tree)
        return
    target = next(
        n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func
    )
    assert not _imports_learner_time(target)
    module_level = [n for n in tree.body if isinstance(n, ast.ImportFrom)]
    assert not any(n.module == "app.core.learner_time" for n in module_level)
