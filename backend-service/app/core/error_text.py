"""What an exception may say in a log line, an error report or a job row.

A wrong-shape error and a failed query quote the value they rejected, which can be a learner's
text. Their type, field, constraint and code location are kept; the value is not.
"""
from __future__ import annotations

import logging
import re
import sys
import traceback
from typing import Any

from fastapi.exceptions import ResponseValidationError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, PendingRollbackError, StatementError

WRONG_SHAPE = (ResponseValidationError, ValidationError)
_DRIVER_PREFIX = re.compile(r"^<class '[^']+'>: ")
_BEFORE_A_VALUE = re.compile(r"^(.*?)(?::|\"|').*$")


def _chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    todo: list[BaseException | None] = [exc]
    while todo:
        current = todo.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        chain.append(current)
        todo.append(current.__cause__ or (None if current.__suppress_context__ else current.__context__))
        if isinstance(current, BaseExceptionGroup):
            todo.extend(current.exceptions)
    return chain


def _is_driver_error(exc: BaseException) -> bool:
    return type(exc).__module__.startswith(("asyncpg", "sqlalchemy.dialects.postgresql.asyncpg"))


def _is_database_error(exc: BaseException) -> bool:
    return isinstance(exc, StatementError) or _is_driver_error(exc)


def _driver_text(exc: BaseException) -> str:
    # DETAIL lines repeat the row.
    text = _DRIVER_PREFIX.sub("", (str(exc).splitlines() or [""])[0])
    state = str(getattr(exc, "sqlstate", None) or "")
    # Constraint and lock errors quote names; data and syntax errors quote what they were given.
    if not state or state.startswith("22") or state == "42601":
        text = _BEFORE_A_VALUE.sub(r"\1", text).strip()
    return f"{text} ({state})" if state else text


def _own_text(exc: BaseException) -> str:
    if isinstance(exc, WRONG_SHAPE):
        fields = [f"{'.'.join(map(str, e.get('loc', ())))}: {e.get('type')}" for e in exc.errors()[:5]]
        return "wrong shape at " + "; ".join(fields)
    if isinstance(exc, PendingRollbackError):
        return "the session needs a rollback after an earlier error"
    if isinstance(exc, DBAPIError):
        return _driver_text(exc.orig) if exc.orig else "database error"
    if isinstance(exc, StatementError):
        return f"{type(exc.orig).__name__} while binding a value"
    if _is_driver_error(exc):
        return _driver_text(exc)
    return str(exc)


def _rewrites(exc: BaseException) -> list[tuple[str, str]]:
    """Every text in the chain that quotes a value, longest first, with what replaces it."""
    pairs: dict[str, str] = {}
    chain = _chain(exc)
    under_database = {id(e.__cause__) for e in chain if _is_database_error(e) and e.__cause__}
    for current in chain:
        raw = str(current)
        clean = _own_text(current)
        if id(current) in under_database and not _is_database_error(current):
            clean = type(current).__name__
        if raw and raw != clean:
            pairs[raw] = clean
    rewrites = sorted(pairs.items(), key=lambda pair: -len(pair[0]))
    # An error's repr escapes its text, and a wrapper may carry the text of its cause.
    changed = [e for e in chain if _apply(str(e), rewrites) != str(e)]
    reprs = [(repr(e), f"{type(e).__name__}({_apply(str(e), rewrites)})") for e in changed]
    return sorted(reprs + rewrites, key=lambda pair: -len(pair[0]))


def _apply(text: str, rewrites: list[tuple[str, str]]) -> str:
    for raw, clean in rewrites:
        text = text.replace(raw, clean)
    return text


def error_message(exc: BaseException) -> str:
    own = _own_text(exc)
    return _apply(own, _rewrites(exc)) if own == str(exc) else own


def _format_chain(exc: BaseException, rewrites: list[tuple[str, str]]) -> str:
    parts = [
        "".join(traceback.format_tb(e.__traceback__)) + f"{type(e).__name__}: {_apply(str(e), rewrites)}"
        for e in reversed(_chain(exc))
    ]
    return "Traceback (most recent call last):\n" + "\n\nThen:\n\n".join(parts)


class _SafeRecordFactory:
    """Every logger of the process builds its records here: ours, uvicorn's and Celery's."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = self._inner(*args, **kwargs)
        logged = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        in_args = record.args if isinstance(record.args, tuple) else ()
        # The exception being handled covers messages built with an f-string.
        errors = {id(e): e for e in (logged, sys.exc_info()[1], *in_args) if isinstance(e, BaseException)}
        for exc in errors.values():
            try:
                rewrites = _rewrites(exc)
                if not rewrites:
                    continue
                record.msg, record.args = _apply(record.getMessage(), rewrites), ()
                if exc is logged:
                    record.exc_text = _format_chain(exc, rewrites)
            except Exception:  # noqa: BLE001 - logging must not fail the caller
                record.msg, record.args = f"{type(exc).__name__} (text withheld)", ()
                record.exc_text = type(exc).__name__ if logged else None
        return record


def install_safe_log_records() -> None:
    current = logging.getLogRecordFactory()
    if not isinstance(current, _SafeRecordFactory):
        logging.setLogRecordFactory(_SafeRecordFactory(current))
