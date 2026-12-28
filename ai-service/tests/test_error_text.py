"""No logger of the process prints a value that a check or the database rejected."""
from __future__ import annotations

import io
import logging

import pytest
from pydantic import BaseModel, ValidationError

from api.core.error_text import error_message, install_safe_log_records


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


def test_the_service_installs_it():
    from pathlib import Path

    assert "\ninstall_safe_log_records()\n" in (Path(__file__).resolve().parents[1] / "api" / "main.py").read_text()
