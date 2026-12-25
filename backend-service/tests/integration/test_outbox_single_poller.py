"""Only one process polls the learner outbox: the one holding the advisory lock."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.services.learner_state_outbox import LearnerStateOutboxWorker, OutboxLeader

TEST_LOCK = (0x7E57_0B0B, 7)


@pytest.fixture
async def pooled_engine(db_engine):
    """The conftest engine uses NullPool; prod pools, and a pooled connection is where a lock can leak."""
    engine = create_async_engine(db_engine.url, pool_size=3, max_overflow=2)
    yield engine
    await engine.dispose()


class _Idle(LearnerStateOutboxWorker):
    async def run_once(self) -> int:
        return 0


def _leader(db_engine) -> OutboxLeader:
    return OutboxLeader(
        engine=db_engine,
        worker_factory=lambda: _Idle(poll_seconds=0.01, idle_max_seconds=0.05),
        lock=TEST_LOCK,
        retry_seconds=0.05,
    )


async def _until(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not await predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.02)


def _flag(fn):
    async def check() -> bool:
        return fn()

    return check


async def _lock_holders(db_engine) -> list[int]:
    async with db_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted"
                " AND classid = :classid AND objid = :objid AND objsubid = 2"
            ),
            {"classid": TEST_LOCK[0], "objid": TEST_LOCK[1]},
        )
        return [row[0] for row in rows]


async def test_exactly_one_process_polls_and_another_takes_over(pooled_engine):
    first, second = _leader(pooled_engine), _leader(pooled_engine)
    first.start()
    await _until(_flag(lambda: first.is_leader))
    second.start()
    await asyncio.sleep(0.3)  # several retries
    assert first.is_leader and not second.is_leader
    assert len(await _lock_holders(pooled_engine)) == 1

    await first.stop()
    await _until(_flag(lambda: second.is_leader))
    assert not first.is_leader
    await second.stop()
    assert not second.is_leader


async def test_stopping_the_leader_releases_the_lock_on_a_pooled_connection(pooled_engine):
    leader = _leader(pooled_engine)
    leader.start()
    await _until(_flag(lambda: leader.is_leader))
    assert len(await _lock_holders(pooled_engine)) == 1
    await leader.stop()

    assert await _lock_holders(pooled_engine) == []


async def test_a_killed_leader_connection_hands_over(pooled_engine):
    first, second = _leader(pooled_engine), _leader(pooled_engine)
    first.start()
    await _until(_flag(lambda: first.is_leader))
    second.start()
    [old_pid] = await _lock_holders(pooled_engine)

    async with pooled_engine.connect() as conn:
        await conn.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": old_pid})

    async def new_holder() -> bool:
        holders = await _lock_holders(pooled_engine)
        return len(holders) == 1 and holders[0] != old_pid

    await _until(new_holder)
    await _until(_flag(lambda: first.is_leader != second.is_leader))
    await first.stop()
    await second.stop()

    async def released() -> bool:
        return await _lock_holders(pooled_engine) == []

    await _until(released)


async def test_cancelling_the_leader_leaves_no_lock_held(pooled_engine):
    leader = _leader(pooled_engine)
    leader.start()
    await _until(_flag(lambda: leader.is_leader))
    leader._task.cancel()
    await asyncio.gather(leader._task, return_exceptions=True)
    leader._task = None

    async def released() -> bool:
        return await _lock_holders(pooled_engine) == []

    await _until(released)  # the invalidated connection's backend exits and drops the lock
    assert not leader.is_leader
