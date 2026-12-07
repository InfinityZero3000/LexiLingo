"""Concurrent identical reads share one execution.

The app opens with a fan-out that asks for the same per-user resource two or three times at once
(weekly progress x3, level-full x3, streak x3). Once the first one has filled the response cache the
rest are cheap, but the ones already running when it was still empty each paid the full cost. Here the
first caller runs; the others wait for its result. Per process only: two workers may still compute twice.
"""

import asyncio
import functools
import logging
from typing import Any, Awaitable, Callable, Hashable

logger = logging.getLogger(__name__)


class SingleFlight:
    def __init__(self) -> None:
        self._inflight: dict[Hashable, asyncio.Future[Any]] = {}

    async def run(self, key: Hashable, fn: Callable[[], Awaitable[Any]]) -> Any:
        waited = self._inflight.get(key)
        if waited is not None:
            try:
                return await asyncio.shield(waited)
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if not waited.cancelled() or (task is not None and task.cancelling()):
                    raise  # this caller was cancelled, not just the one it waited for
            except Exception:
                pass
            return await fn()  # the first caller failed or went away: do not inherit that, run our own

        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        try:
            result = await fn()
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                future.cancel()
            else:
                future.set_exception(exc)
                future.exception()  # mark retrieved: nobody may be waiting
            raise
        else:
            future.set_result(result)
            return result
        finally:
            if self._inflight.get(key) is future:
                del self._inflight[key]


_FLIGHTS = SingleFlight()


def coalesce_per_user(name: str):
    """Decorate a read handler whose answer depends only on `current_user` and its own scalar arguments."""

    def decorate(handler):
        @functools.wraps(handler)
        async def wrapper(*args, **kwargs):
            user = kwargs.get("current_user")
            if user is None:
                return await handler(*args, **kwargs)
            params = tuple(
                sorted(
                    (k, repr(v))
                    for k, v in kwargs.items()
                    if k not in ("db", "current_user") and isinstance(v, (str, int, float, bool, type(None)))
                )
            )
            return await _FLIGHTS.run((name, str(user.id), params), lambda: handler(*args, **kwargs))

        return wrapper

    return decorate
