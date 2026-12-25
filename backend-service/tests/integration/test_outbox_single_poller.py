"""Only one process polls the learner outbox: the one holding the advisory lock."""

import asyncio

from sqlalchemy import text

from app.services.learner_state_outbox import LearnerStateOutboxWorker, OutboxLeader

TEST_LOCK_KEY = 0x7E57_0B0B


class _Idle(LearnerStateOutboxWorker):
    async def run_once(self) -> int:
        return 0


def _leader(db_engine) -> OutboxLeader:
    return OutboxLeader(
        engine=db_engine,
        worker_factory=lambda: _Idle(poll_seconds=0.01, idle_max_seconds=0.05),
        lock_key=TEST_LOCK_KEY,
        retry_seconds=0.05,
    )


async def _until(predicate, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.02)


async def test_exactly_one_process_polls_and_another_takes_over(db_engine):
    first, second = _leader(db_engine), _leader(db_engine)
    first.start()
    await _until(lambda: first.is_leader)
    second.start()
    await asyncio.sleep(0.3)  # several retries
    assert first.is_leader and not second.is_leader

    await first.stop()
    await _until(lambda: second.is_leader)
    assert not first.is_leader
    await second.stop()
    assert not second.is_leader


async def _advisory_locks_held(db_engine) -> int:
    async with db_engine.connect() as conn:
        return await conn.scalar(
            text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = :k"),
            {"k": TEST_LOCK_KEY},
        )


async def test_stopping_the_leader_releases_the_lock_on_a_pooled_connection(db_engine):
    leader = _leader(db_engine)
    leader.start()
    await _until(lambda: leader.is_leader)
    assert await _advisory_locks_held(db_engine) == 1
    await leader.stop()

    assert await _advisory_locks_held(db_engine) == 0
