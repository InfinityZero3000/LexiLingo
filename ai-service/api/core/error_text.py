"""What an exception may say in a log line, an error report or a job row.

A wrong-shape error quotes the value it rejected, which can be a learner's text. Its type, field
and code location are kept; the value is not. Twin of backend-service/app/core/error_text.py.
"""
from __future__ import annotations

import logging
import sys
import traceback
from typing import Any

from fastapi.exceptions import ResponseValidationError
from pydantic import ValidationError

WRONG_SHAPE = (ResponseValidationError, ValidationError)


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


def _own_text(exc: BaseException) -> str:
    if isinstance(exc, WRONG_SHAPE):
        fields = [f"{'.'.join(map(str, e.get('loc', ())))}: {e.get('type')}" for e in exc.errors()[:5]]
        return "wrong shape at " + "; ".join(fields)
    return str(exc)


def _rewrites(exc: BaseException) -> list[tuple[str, str]]:
    """Every text in the chain that quotes a value, longest first, with what replaces it."""
    pairs: dict[str, str] = {}
    chain = _chain(exc)
    for current in chain:
        raw = str(current)
        clean = _own_text(current)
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
    """Every logger of the process builds its records here: ours and uvicorn's."""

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
