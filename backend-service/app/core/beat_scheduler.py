"""Celery beat that reports each tick, so a container whose beat died turns unhealthy."""

from typing import Any

from celery.beat import Scheduler

from app.core.celery_status import record_beat_tick


class HeartbeatScheduler(Scheduler):
    def tick(self, *args: Any, **kwargs: Any) -> float:
        delay = super().tick(*args, **kwargs)
        record_beat_tick()
        return delay
