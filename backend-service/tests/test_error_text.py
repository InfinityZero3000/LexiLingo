"""No logger of the process prints a value that a check or the database rejected."""
from __future__ import annotations

import io
import logging

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import DataError, IntegrityError, PendingRollbackError, StatementError

from app.core.error_text import error_message, install_safe_log_records


# Named, because a traceback prints the source line.
LEARNER_TEXT = "PRIVATE"


class Answer(BaseModel):
    count: int


def wrong_shape() -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        Answer(count=LEARNER_TEXT)
    assert "PRIVATE" in str(caught.value)
    return caught.value


@pytest.fixture
def out():
    factory = logging.getLogRecordFactory()
    install_safe_log_records()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    root.addHandler(handler)
    yield stream
    root.removeHandler(handler)
    logging.setLogRecordFactory(factory)


def raise_wrapped(kind: str) -> None:
    exc = wrong_shape()
    if kind == "plain":
        raise exc
    if kind == "cause":
        raise RuntimeError("grading failed") from exc
    if kind == "quoted":
        raise RuntimeError(f"grading failed: {exc}") from exc
    if kind == "group":
        raise ExceptionGroup("workers", [exc])
    try:
        raise exc
    except ValidationError:
        raise KeyError("grading failed")  # noqa: B904 - the implicit context is the case


@pytest.mark.parametrize("kind", ["plain", "cause", "quoted", "group", "context"])
def test_the_value_is_gone_and_the_place_stays(out, kind):
    log = logging.getLogger("uvicorn.error")
    try:
        raise_wrapped(kind)
    except Exception as exc:
        log.exception("Exception in ASGI application")
        log.error(f"failed: {exc}")
        log.error("failed: %s %r", exc, exc)
        assert "PRIVATE" not in error_message(exc)
    text = out.getvalue()
    assert "PRIVATE" not in text
    assert "count: int_parsing" in text
    assert "raise_wrapped" in text


def test_other_errors_print_as_before(out):
    try:
        raise ValueError("plain reason")
    except ValueError:
        logging.getLogger("x").exception("step %s failed", 3)
    text = out.getvalue()
    assert text.startswith("step 3 failed\nTraceback (most recent call last):")
    assert text.rstrip().endswith("ValueError: plain reason")


def test_installing_twice_keeps_one_layer(out):
    factory = logging.getLogRecordFactory()
    install_safe_log_records()
    assert logging.getLogRecordFactory() is factory


class _Driver(Exception):
    def __init__(self, text: str, sqlstate: str | None = None) -> None:
        super().__init__(text)
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("text", "sqlstate", "kept"),
    [
        ('malformed array literal: "PRIVATE"', "22P02", "malformed array literal (22P02)"),
        ('date/time field value out of range: "PRIVATE"', "22008", "date/time field value out of range (22008)"),
        ('value "PRIVATE" is out of range for type integer', "22003", "value (22003)"),
        ('syntax error in tsquery: "PRIVATE"', "42601", "syntax error in tsquery (42601)"),
        ("canceling statement due to statement timeout", "57014", "canceling statement due to statement timeout (57014)"),
    ],
)
def test_database_errors_keep_the_problem_only(text, sqlstate, kept):
    assert error_message(DataError(None, None, _Driver(text, sqlstate))) == kept


def test_a_constraint_keeps_its_name():
    exc = IntegrityError(None, None, _Driver('duplicate key violates "words_key"\nDETAIL: Key (w)=(PRIVATE)', "23505"))
    assert error_message(exc) == 'duplicate key violates "words_key" (23505)'


def test_a_value_that_cannot_be_bound_or_a_broken_session_is_not_quoted(out):
    bind = StatementError("'PRIVATE' is not among the enum values", None, None, LookupError("'PRIVATE' is not among"))
    bind.__cause__ = bind.orig
    broken = PendingRollbackError("Original exception was: PRIVATE")
    for exc in (bind, broken):
        assert "PRIVATE" not in error_message(exc)
        logging.getLogger("x").error("failed", exc_info=exc)
    assert "PRIVATE" not in out.getvalue()


def test_a_failed_celery_task_does_not_print_the_value(out):
    from app.core.celery_app import celery_app

    if celery_app is None:
        pytest.skip("celery is not installed")

    @celery_app.task(name="tests.wrong_shape")
    def fails() -> None:
        raise wrong_shape()

    try:
        fails.apply()
    finally:
        celery_app.tasks.pop("tests.wrong_shape")
    assert "tests.wrong_shape" in out.getvalue()
    assert "PRIVATE" not in out.getvalue()


def test_both_processes_install_it():
    from pathlib import Path

    app = Path(__file__).resolve().parents[1] / "app"
    for entry in ("main.py", "core/celery_app.py"):
        assert "\ninstall_safe_log_records()\n" in (app / entry).read_text()
