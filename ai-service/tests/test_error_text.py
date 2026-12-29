"""No logger of the process prints a value that a check or the database rejected."""
from __future__ import annotations

import io
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from api.core.error_text import clean_sentry_event, error_message, install_safe_log_records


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


@pytest.mark.parametrize("module", ["api.core", "api.main"])
def test_every_entry_point_installs_it(module):
    """Scripts and the content CLI import api.core only; a fresh process has no fixture to help it."""
    code = (
        f"import {module}, logging\n"
        "assert type(logging.getLogRecordFactory()).__name__ == '_SafeRecordFactory'\n"
        "assert logging.getLogger('httpx').level == logging.WARNING\n"
    )
    root = Path(__file__).resolve().parents[1]
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
    env |= {"PYTHONPATH": str(root), "SECRET_KEY": "test-import-check-not-a-runtime-secret"}
    run = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-2000:]


def test_a_failed_mongo_write_does_not_print_the_document(out):
    from pymongo.errors import BulkWriteError, DuplicateKeyError, OperationFailure

    duplicate = {
        "index": 0,
        "code": 11000,
        "errmsg": "E11000 duplicate key error collection: db.lexi_messages index: session_id_1 dup key: { id: \"PRIVATE\" }",
        "op": {"content": "PRIVATE"},
    }
    errors = [
        BulkWriteError({"writeErrors": [duplicate]}),
        DuplicateKeyError(duplicate["errmsg"], 11000, duplicate),
        OperationFailure("bad value PRIVATE", 121, {"code": 121, "codeName": "DocumentValidationFailure"}),
    ]
    for exc in errors:
        logging.getLogger("x").error("save failed: %s", exc, exc_info=exc)
    assert "PRIVATE" not in out.getvalue()
    assert "index: session_id_1" in error_message(errors[0])
    assert error_message(errors[0]) == error_message(errors[1])
    assert error_message(errors[2]) == "mongo error 121 DocumentValidationFailure"
