"""Threads for CPU work whose cost a stranger can choose, kept apart from the shared pool."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

from fastapi import HTTPException, status

T = TypeVar("T")

POOL_WAIT_SECONDS = 5.0


class BoundedPool:
    """At most `workers` jobs; a caller waits a few seconds for a place, then gets a 503.

    The default executor also hashes passwords, so it must never run work like this.
    """

    def __init__(self, workers: int, name: str) -> None:
        self._workers = workers
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self._running = 0
        self._lock = threading.Lock()

    def _take(self) -> bool:
        with self._lock:
            if self._running >= self._workers:
                return False
            self._running += 1
            return True

    def _done(self, _: Future) -> None:
        with self._lock:
            self._running -= 1

    async def run(self, work: Callable[..., T], *args: object) -> T:
        give_up_at = time.monotonic() + POOL_WAIT_SECONDS
        while not self._take():
            if time.monotonic() >= give_up_at:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Too many pages are being read, please try again",
                    headers={"Retry-After": "10"},
                )
            await asyncio.sleep(0.05)
        job = self._pool.submit(work, *args)
        # On the thread, not the request: a caller that leaves does not stop the work.
        job.add_done_callback(self._done)
        return await asyncio.wrap_future(job)
