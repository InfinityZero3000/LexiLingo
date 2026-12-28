"""No logger of the process prints a value that a check or the database rejected."""
from __future__ import annotations

import io
import logging
import time

import httpx
import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import DataError, IntegrityError, PendingRollbackError, StatementError

from app.core.error_text import clean_sentry_event, error_message, install_safe_log_records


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
    level = root.level
    root.addHandler(handler)
    yield stream
    root.removeHandler(handler)
    root.setLevel(level)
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


def test_an_error_that_logs_while_it_is_printed_cannot_loop(out):
    class Chatty(Exception):
        def __str__(self) -> str:
            logging.getLogger("x").info("printing")
            return "chatty"

    try:
        raise Chatty() from wrong_shape()
    except Chatty as exc:
        logging.getLogger("x").error("failed: %s", exc)
        assert error_message(exc) == "chatty"
    assert "failed: chatty" in out.getvalue()


def test_an_error_that_cannot_be_printed_keeps_the_message(out):
    class Broken(Exception):
        def __str__(self) -> str:
            raise RuntimeError("no text")

    try:
        raise Broken()
    except Broken:
        logging.getLogger("x").error("hello %s", 1)
    assert out.getvalue() == "hello 1\n"


def test_a_log_call_that_cannot_be_cleaned_is_withheld_and_never_raises(out, capsys):
    class Broken(Exception):
        def __str__(self) -> str:
            raise RuntimeError("no text")

    log = logging.getLogger("x")
    try:
        raise Broken()
    except Broken as exc:
        log.error(exc)
    try:
        raise wrong_shape()
    except ValidationError as exc:
        log.error(f"{exc}", "extra")
    assert out.getvalue().count("withheld") == 2
    assert "PRIVATE" not in out.getvalue() + capsys.readouterr().err


def test_a_large_error_does_not_stall_the_line_that_is_logged_with_it(out):
    class Many(BaseModel):
        items: list[int]

    try:
        Many(items=[LEARNER_TEXT] * 2000)
    except ValidationError as exc:
        started = time.perf_counter()
        logging.getLogger("x").error("failed: %s", exc)
        assert time.perf_counter() - started < 1
    assert "PRIVATE" not in out.getvalue()


def test_a_cut_or_late_text_and_a_nested_argument_are_covered(out):
    exc = wrong_shape()
    late = str(exc)
    log = logging.getLogger("x")
    log.error("cut %s", late[:125])
    log.error(f"late {late}")
    log.error("gathered %s", [exc])
    log.error("as a value %s", {"error": exc})
    try:
        raise RuntimeError("bad " + late[:125]) from None
    except RuntimeError:
        log.exception("cut inside another error")
    assert out.getvalue().count("\n") >= 5
    assert "PRI" not in out.getvalue()


def test_notes_and_a_bad_log_call(out, capsys):
    exc = wrong_shape()
    exc.add_note("while grading")
    log = logging.getLogger("x")
    log.error("failed", exc_info=exc)
    log.error("%d answers", exc)
    assert "while grading" in out.getvalue()
    assert "PRIVATE" not in out.getvalue() + capsys.readouterr().err


def test_sentry_gets_the_same_text():
    exc = wrong_shape()
    event = {"exception": {"values": [{"type": "ValidationError", "value": str(exc)}]}, "level": "error"}
    cleaned = clean_sentry_event(event, {"exc_info": (type(exc), exc, None)})
    assert cleaned["level"] == "error"
    assert cleaned["exception"]["values"][0]["value"].startswith("wrong shape at count")
    assert clean_sentry_event({"message": "ok"}, {}) == {"message": "ok"}


def test_outgoing_urls_are_not_logged(out):
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    logging.getLogger().setLevel(logging.INFO)
    with httpx.Client(transport=transport) as client:
        client.get("http://ai/translate", params={"text": LEARNER_TEXT})
    assert "PRIVATE" not in out.getvalue()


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
        ("canceling statement due to statement timeout", "57014", "canceling statement due to statement timeout"),
        ("cannot perform operation: another operation is in progress", None,
         "cannot perform operation: another operation is in progress"),
    ],
)
def test_database_errors_keep_the_problem_only(text, sqlstate, kept):
    assert error_message(DataError(None, None, _Driver(text, sqlstate))) == kept


def test_a_constraint_keeps_its_name():
    exc = IntegrityError(None, None, _Driver('duplicate key violates "words_key"\nDETAIL: Key (w)=(PRIVATE)', "23505"))
    assert error_message(exc) == 'duplicate key violates "words_key"'


def test_a_value_that_cannot_be_bound_or_a_broken_session_is_not_quoted(out):
    bind = StatementError("'PRIVATE' is not among the enum values", None, None, LookupError("'PRIVATE' is not among"))
    bind.__cause__ = bind.orig
    broken = PendingRollbackError("Original exception was: PRIVATE")
    for exc in (bind, broken):
        assert "PRIVATE" not in error_message(exc)
        logging.getLogger("x").error("failed", exc_info=exc)
    assert "PRIVATE" not in out.getvalue()


def test_a_failed_celery_task_does_not_print_the_value(out):
    pytest.importorskip("celery")
    from app.core.celery_app import celery_app

    @celery_app.task(name="tests.wrong_shape")
    def fails() -> None:
        raise wrong_shape()

    @celery_app.task(name="tests.retries", bind=True, max_retries=3)
    def retries(self) -> None:
        raise self.retry(exc=wrong_shape(), countdown=0)

    try:
        fails.apply()
        retries.apply()
    finally:
        celery_app.tasks.pop("tests.wrong_shape")
        celery_app.tasks.pop("tests.retries")
    assert "tests.wrong_shape" in out.getvalue()
    assert "tests.retries" in out.getvalue()
    assert "PRIVATE" not in out.getvalue()


def test_both_processes_install_it():
    from pathlib import Path

    app = Path(__file__).resolve().parents[1] / "app"
    for entry in ("main.py", "core/celery_app.py"):
        assert "\ninstall_safe_log_records()\n" in (app / entry).read_text()


def test_a_short_cause_does_not_rewrite_the_rest_of_the_line(out):
    bind = StatementError("1", None, None, ValueError("1"))
    bind.__cause__ = bind.orig
    try:
        raise bind
    except StatementError:
        logging.getLogger("x").error("job 101 step 1 of 12")
    assert out.getvalue() == "job 101 step 1 of 12\n"
