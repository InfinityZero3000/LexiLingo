"""A scheduled or dispatched task the worker never imported dies silently.

`app.tasks.notification_campaign` defined a task and a route dispatched it with
.delay(), but the module was missing from celery_app's include list, so the
worker rejected every message as an unregistered task.
"""

import importlib
import pathlib
import re

import pytest

from app.core.celery_app import celery_app

TASKS_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "tasks"


@pytest.fixture(scope="module")
def registered_tasks() -> set[str]:
    for module in celery_app.conf.include or []:
        importlib.import_module(module)
    return set(celery_app.tasks.keys())


def test_every_module_defining_a_task_is_imported_by_the_worker():
    defined_in = {
        f"app.tasks.{path.stem}"
        for path in TASKS_DIR.glob("*.py")
        if path.stem != "__init__" and "@celery_app.task" in path.read_text()
    }
    missing = defined_in - set(celery_app.conf.include or [])
    assert not missing, (
        f"Task modules missing from celery_app include=[]: {sorted(missing)}. "
        "The worker cannot run a task it never imported."
    )


def test_scheduled_tasks_are_registered(registered_tasks: set[str]):
    scheduled = {
        entry["task"] for entry in (celery_app.conf.beat_schedule or {}).values()
    }
    unknown = scheduled - registered_tasks
    assert not unknown, f"beat_schedule references unregistered tasks: {sorted(unknown)}"


def test_declared_task_names_match_their_module(registered_tasks: set[str]):
    """A task named after the wrong module is unroutable in the same way."""
    mismatched = []
    for path in TASKS_DIR.glob("*.py"):
        for name in re.findall(
            r'@celery_app\.task\(\s*name="([\w.]+)"', path.read_text()
        ):
            if not name.startswith(f"app.tasks.{path.stem}."):
                mismatched.append(f"{path.name}: {name}")
    assert not mismatched, f"Task names not matching their module: {mismatched}"


def test_beat_keeps_its_schedule_out_of_a_file():
    """The file-backed scheduler dies at random when beat is embedded in the worker."""
    from celery.beat import PersistentScheduler
    from celery.utils.imports import symbol_by_name

    scheduler = symbol_by_name(celery_app.conf.beat_scheduler)
    assert not issubclass(scheduler, PersistentScheduler)
    entries = scheduler(app=celery_app, schedule_filename="/nonexistent/schedule").schedule
    assert set(celery_app.conf.beat_schedule) <= set(entries)


def test_every_beat_tick_is_recorded(monkeypatch):
    """The container healthcheck reads this; a scheduler that stops ticking must stop recording."""
    from celery.utils.imports import symbol_by_name

    from app.core import beat_scheduler

    ticks = []
    monkeypatch.setattr(beat_scheduler, "record_beat_tick", lambda: ticks.append(1))
    scheduler = symbol_by_name(celery_app.conf.beat_scheduler)(app=celery_app, lazy=True)
    scheduler.data = {}
    assert scheduler.tick() > 0
    assert ticks == [1]


def test_task_results_are_not_stored_by_default():
    """Results nobody read filled Redis with celery-task-meta keys (~11k, 95% of keys)."""
    assert celery_app.conf.task_ignore_result is True
    assert celery_app.conf.result_expires == 3600


_RESULT_READS = re.compile(
    r"\b(AsyncResult|GroupResult)\b"
    r"|\.ready\(\)"
    r"|\.(get|wait)\(\s*(timeout|propagate|interval)\s*="
    r"|\.(delay|apply_async)\([^\n]*\)\s*\.(get|wait)\("
)
_DISPATCHED = re.compile(r"(\w+)\s*=\s*[\w.]+\.(?:delay|apply_async)\(")


def _reads_a_task_result(source: str) -> bool:
    if _RESULT_READS.search(source):
        return True
    # `result = task.delay(...)` then `result.get()` / `result.wait()`; a later `result.get("key")`
    # on a dict that reuses the name (routes/ranking_agent.py) is not a task result
    return any(
        re.search(rf"\b{re.escape(name)}\.(get|wait)\(\s*(\)|\w+\s*=)", source)
        for name in set(_DISPATCHED.findall(source))
    )


def test_no_code_waits_on_a_task_result():
    """With results off, `.get()` / `.wait()` / `.ready()` on an AsyncResult would wait forever."""
    root = TASKS_DIR.parents[1]
    offenders = [
        str(path.relative_to(root))
        for folder in ("app", "scripts")
        for path in (root / folder).rglob("*.py")
        if _reads_a_task_result(path.read_text())
    ]
    assert not offenders, (
        f"{offenders} read a task result; give that task ignore_result=False and update this test"
    )


def test_the_result_read_detector_sees_the_usual_forms():
    assert _reads_a_task_result("r = run_job.delay(job_id)\nr.get()")
    assert _reads_a_task_result("r = run_job.apply_async(args=[1])\nr.wait()")
    assert _reads_a_task_result("run_job.delay(1).get()")
    assert _reads_a_task_result("AsyncResult(task_id)")
    assert not _reads_a_task_result("result = run_job.delay(job_id)\njob.celery_task_id = result.id")
    assert not _reads_a_task_result("value = payload.get('x')")
    assert not _reads_a_task_result("result = run_job.delay(1)\nresult = run()\nresult.get('n', 0)")


def test_long_tasks_have_their_own_queue_limits_and_worker(registered_tasks: set[str]):
    """The default worker is one thread with no time limits, so minutes-long jobs run elsewhere."""
    from app.core.celery_app import (
        LONG_HARD_LIMIT_SECONDS,
        LONG_QUEUE,
        LONG_SOFT_LIMIT_SECONDS,
        LONG_TASKS,
        long_task_routes,
    )

    assert set(LONG_TASKS) <= registered_tasks
    assert long_task_routes(False) == {}
    assert long_task_routes(True) == {name: {"queue": LONG_QUEUE} for name in LONG_TASKS}
    # Redis hands an unacknowledged task to another worker after an hour.
    assert LONG_SOFT_LIMIT_SECONDS < LONG_HARD_LIMIT_SECONDS < 3600

    compose = (TASKS_DIR.parents[2] / "docker-compose.yml").read_text()
    routed = compose.count('CELERY_LONG_QUEUE_ENABLED: "true"')
    assert routed and re.search(rf"worker -Q {LONG_QUEUE} .*--pool=prefork", compose), (
        "tasks routed to the long queue need a prefork worker that reads it"
    )
    assert re.search(r"worker -Q celery --beat", compose), (
        "without -Q the beat worker also reads `long` after a Redis reconnect"
    )
