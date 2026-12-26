"""An idle outbox worker backs off instead of claiming ten times a second, and wakes for new work."""

import asyncio

from app.services.learner_state_outbox import LearnerStateOutboxWorker


class _Counting(LearnerStateOutboxWorker):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.claims = 0
        self.next_batch = 0

    async def run_once(self) -> int:
        self.claims += 1
        batch, self.next_batch = self.next_batch, 0
        return batch


async def test_idle_polling_backs_off():
    worker = _Counting(poll_seconds=0.01, idle_max_seconds=0.2)
    worker.start()
    await asyncio.sleep(0.6)
    await worker.stop()

    # fixed 10 ms polling would claim about 60 times; doubling to a 0.2 s ceiling needs under 15
    assert worker.claims < 15


async def test_wake_makes_new_work_run_at_once():
    worker = _Counting(poll_seconds=0.01, idle_max_seconds=5.0)
    worker.start()
    await asyncio.sleep(0.3)  # long enough to have backed off well past 0.1 s
    before = worker.claims

    worker.next_batch = 1
    worker.wake()
    await asyncio.sleep(0.05)
    await worker.stop()

    assert worker.claims > before


async def test_work_found_resets_the_poll_interval():
    worker = _Counting(poll_seconds=0.01, idle_max_seconds=5.0)
    worker.start()
    await asyncio.sleep(0.2)
    worker.next_batch = 3
    worker.wake()
    await asyncio.sleep(0.2)
    await worker.stop()

    # after a busy pass the loop polls fast again, so it claims several times in the next 0.2 s
    assert worker.claims >= 6


def test_idle_ceiling_default_is_five_seconds():
    """One poller and only chat/retries in the outbox: 1 s idle polling bought nothing (prod: ~18 scans/s)."""
    from app.core.config import Settings

    assert Settings.model_fields["LEARNER_STATE_OUTBOX_IDLE_MAX_MS"].default == 5000
