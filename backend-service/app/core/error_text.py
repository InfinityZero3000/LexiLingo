"""What an exception may say in a log line, an error report, an answer or a job row.

A wrong-shape error and a failed query quote the value they rejected, which can be a learner's
text. Their type, field, constraint and code location are kept; the value is not.
"""
from __future__ import annotations

import logging
import re
import sys
import threading
import traceback
from typing import Any

from fastapi.exceptions import ResponseValidationError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, PendingRollbackError, StatementError

WRONG_SHAPE = (ResponseValidationError, ValidationError)
_DRIVER_PREFIX = re.compile(r"^<class '[^']+'>: ")
_BEFORE_A_VALUE = re.compile(r"^(.*?)(?::|\"|').*$")
# Texts cut short, or logged after their except block, no longer match the exception.
_BACKSTOP = re.compile(r"input_value=.*?(?=, input_type=|\n|$)|DETAIL:[^\n]*")
# Shorter than this, a text is replaced only where it stands alone: "1" is also part of "step 10".
_MIN_ANYWHERE = 8
_inside = threading.local()


def _text(exc: BaseException) -> str:
    try:
        return str(exc)
    except Exception:  # noqa: BLE001 - an exception may fail to print itself
        return type(exc).__name__


def _repr(exc: BaseException) -> str:
    try:
        return repr(exc)
    except Exception:  # noqa: BLE001
        return type(exc).__name__


def _chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    todo: list[Any] = [exc]
    while todo:
        current = todo.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        chain.append(current)
        todo.append(current.__cause__ or (None if current.__suppress_context__ else current.__context__))
        todo.append(getattr(current, "exc", None))  # Celery's Retry
        if isinstance(current, BaseExceptionGroup):
            todo.extend(current.exceptions)
    return chain


def _is_driver_error(exc: BaseException) -> bool:
    return type(exc).__module__.startswith(("asyncpg", "sqlalchemy.dialects.postgresql.asyncpg"))


def _is_database_error(exc: BaseException) -> bool:
    return isinstance(exc, StatementError) or _is_driver_error(exc)


def _driver_text(exc: BaseException) -> str:
    # DETAIL lines repeat the row.
    text = _DRIVER_PREFIX.sub("", (_text(exc).splitlines() or [""])[0])
    state = str(getattr(exc, "sqlstate", None) or "")
    # Constraint, lock and connection errors quote names; data and syntax errors quote what they were given.
    if state.startswith("22") or state == "42601" or text.startswith("invalid input"):
        text = _BEFORE_A_VALUE.sub(r"\1", text).strip()
        return f"{text} ({state})" if state else text
    return text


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
    return _text(exc)


def _alone(raw: str) -> re.Pattern[str]:
    return re.compile(rf"(?:(?<=: )|\A){re.escape(raw)}(?=\n|\Z)")


class _Rewrites:
    """Every text in a chain that quotes a value, with what replaces it, applied in one pass."""

    def __init__(self, chain: list[BaseException]) -> None:
        pairs: dict[str, str] = {}
        under_database = {id(e.__cause__) for e in chain if _is_database_error(e) and e.__cause__}
        for current in chain:
            raw, clean = _text(current), _own_text(current)
            if id(current) in under_database and not _is_database_error(current):
                clean = type(current).__name__
            if raw and raw != clean:
                pairs[raw] = clean
        self._set(pairs)
        if pairs:
            # An error's repr escapes its text, and a wrapper may carry the text of its cause.
            changed = [e for e in chain if self.apply(_text(e)) != _text(e)]
            self._set({_repr(e): f"{type(e).__name__}({self.apply(_text(e))})" for e in changed} | pairs)

    def _set(self, pairs: dict[str, str]) -> None:
        self._pairs = sorted(pairs.items(), key=lambda pair: -len(pair[0]))

    def __bool__(self) -> bool:
        return bool(self._pairs)

    def apply(self, text: str) -> str:
        # Marks first, so a replacement is never searched again. No regex for long texts: slow to compile.
        used = []
        for number, (raw, clean) in enumerate(self._pairs):
            mark = f"\0{number}\0"
            marked = text.replace(raw, mark) if len(raw) >= _MIN_ANYWHERE else _alone(raw).sub(mark, text)
            if marked != text:
                text = marked
                used.append((mark, clean))
        for mark, clean in used:
            text = text.replace(mark, clean)
        return text


def _rewrites(exc: BaseException) -> _Rewrites:
    return _Rewrites(_chain(exc))


def _withhold(text: str) -> str:
    if "input_value=" not in text and "DETAIL:" not in text:
        return text
    return _BACKSTOP.sub(lambda m: m.group()[: 12 if m.group()[0] == "i" else 7] + "[withheld]", text)


def error_message(exc: BaseException) -> str:
    own = _own_text(exc)
    return _withhold(_rewrites(exc).apply(own)) if own == _text(exc) else own


def _format_chain(exc: BaseException, rewrites: _Rewrites) -> str:
    parts = []
    for e in reversed(_chain(exc)):
        lines = [f"{type(e).__name__}: {_text(e)}", *map(str, getattr(e, "__notes__", ()))]
        said = "\n".join(_withhold(rewrites.apply(line)) for line in lines)
        parts.append("".join(traceback.format_tb(e.__traceback__)) + said)
    return "Traceback (most recent call last):\n" + "\n\nThen:\n\n".join(parts)


def _errors_in(args: Any) -> list[BaseException]:
    found: list[BaseException] = []
    for arg in args.values() if isinstance(args, dict) else args if isinstance(args, tuple) else ():
        items = arg.values() if isinstance(arg, dict) else arg if isinstance(arg, (list, tuple)) else (arg,)
        found.extend(item for item in items if isinstance(item, BaseException))
    return found


def _clean_record(record: logging.LogRecord) -> None:
    logged = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
    # The exception being handled covers messages built with an f-string.
    errors = {id(e): e for e in (logged, sys.exc_info()[1], *_errors_in(record.args)) if e is not None}
    before = message = record.getMessage()
    for exc in errors.values():
        rewrites = _rewrites(exc)
        message = rewrites.apply(message)
        if exc is logged and (rewrites or any(_withhold(_text(e)) != _text(e) for e in _chain(exc))):
            record.exc_text = _format_chain(exc, rewrites)
    message = _withhold(message)
    if message != before:
        record.msg, record.args = message, ()


class _SafeRecordFactory:
    """Every logger of the process builds its records here: ours, uvicorn's and Celery's."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = self._inner(*args, **kwargs)
        # An exception or argument that logs while it is printed must not come back in here.
        if getattr(_inside, "active", False):
            return record
        handling = sys.exc_info()[1]
        _inside.active = True
        try:
            _clean_record(record)
        except Exception:  # noqa: BLE001 - logging must not fail the caller
            # Usually a badly formatted call: its handler would print the arguments. The place is in the record.
            if handling or record.exc_info or _errors_in(record.args):
                record.msg, record.args = "log text withheld: it could not be cleaned", ()
                record.exc_text = "(withheld)" if record.exc_info else None
        finally:
            _inside.active = False
        return record


def install_safe_log_records() -> None:
    # At INFO these print every outgoing URL, with the learner's word or a provider's key in it.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    current = logging.getLogRecordFactory()
    if not isinstance(current, _SafeRecordFactory):
        logging.setLogRecordFactory(_SafeRecordFactory(current))


def clean_sentry_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """`before_send` of Sentry, which reads the exception itself rather than a log record."""
    info = hint.get("exc_info")
    rewrites = _rewrites(info[1]) if info and info[1] is not None else _Rewrites([])

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return _withhold(rewrites.apply(value))
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(item) for item in value]
        return value

    cleaned = clean(event)
    for part in ("data", "query_string", "cookies", "headers"):
        (cleaned.get("request") or {}).pop(part, None)
    return cleaned
