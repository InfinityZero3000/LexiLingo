"""Identical concurrent reads share one execution; failures and cancellations are not inherited."""

import asyncio

import pytest

from app.core.single_flight import SingleFlight, coalesce_per_user


class _User:
    def __init__(self, id_):
        self.id = id_


async def test_concurrent_callers_share_one_run():
    flight, runs, gate = SingleFlight(), 0, asyncio.Event()

    async def work():
        nonlocal runs
        runs += 1
        await gate.wait()
        return {"n": runs}

    tasks = [asyncio.create_task(flight.run("k", work)) for _ in range(3)]
    await asyncio.sleep(0)
    gate.set()

    assert [await t for t in tasks] == [{"n": 1}] * 3
    assert runs == 1


async def test_sequential_calls_each_run():
    flight, runs = SingleFlight(), 0

    async def work():
        nonlocal runs
        runs += 1
        return runs

    assert await flight.run("k", work) == 1
    assert await flight.run("k", work) == 2


async def test_different_keys_do_not_share():
    flight = SingleFlight()
    gate = asyncio.Event()

    async def work(v):
        await gate.wait()
        return v

    a = asyncio.create_task(flight.run("a", lambda: work("a")))
    b = asyncio.create_task(flight.run("b", lambda: work("b")))
    await asyncio.sleep(0)
    gate.set()
    assert (await a, await b) == ("a", "b")


async def test_a_failed_first_caller_does_not_fail_the_others():
    flight, calls, gate = SingleFlight(), [], asyncio.Event()

    async def work():
        calls.append(1)
        if len(calls) == 1:
            await gate.wait()
            raise RuntimeError("boom")
        return "ok"

    first = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    follower = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    gate.set()

    with pytest.raises(RuntimeError):
        await first
    assert await follower == "ok"


async def test_a_cancelled_first_caller_does_not_cancel_the_others():
    flight, calls = SingleFlight(), []

    async def work():
        calls.append(1)
        if len(calls) == 1:
            await asyncio.sleep(10)
        return "ok"

    first = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    follower = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    first.cancel()

    assert await follower == "ok"
    with pytest.raises(asyncio.CancelledError):
        await first


async def test_a_cancelled_follower_leaves_the_first_caller_alone():
    flight, gate = SingleFlight(), asyncio.Event()

    async def work():
        await gate.wait()
        return "ok"

    first = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    follower = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    follower.cancel()
    gate.set()

    assert await first == "ok"
    with pytest.raises(asyncio.CancelledError):
        await follower


async def test_decorator_keys_by_user_and_arguments():
    runs, gate = [], asyncio.Event()

    @coalesce_per_user("t")
    async def handler(page=1, db=None, current_user=None):
        runs.append((current_user.id, page))
        await gate.wait()
        return (current_user.id, page)

    jobs = [
        asyncio.create_task(handler(page=1, db=object(), current_user=_User("u1"))),
        asyncio.create_task(handler(page=1, db=object(), current_user=_User("u1"))),
        asyncio.create_task(handler(page=2, db=object(), current_user=_User("u1"))),
        asyncio.create_task(handler(page=1, db=object(), current_user=_User("u2"))),
    ]
    await asyncio.sleep(0)
    gate.set()
    results = [await j for j in jobs]

    assert results == [("u1", 1), ("u1", 1), ("u1", 2), ("u2", 1)]
    assert sorted(runs) == [("u1", 1), ("u1", 2), ("u2", 1)]


async def test_anonymous_callers_are_never_coalesced():
    runs = 0

    @coalesce_per_user("t")
    async def handler(db=None, current_user=None):
        nonlocal runs
        runs += 1
        await asyncio.sleep(0)
        return runs

    await asyncio.gather(handler(db=None, current_user=None), handler(db=None, current_user=None))
    assert runs == 2


async def test_a_follower_cancelled_together_with_the_first_caller_stays_cancelled():
    flight, calls = SingleFlight(), []

    async def work():
        calls.append(1)
        await asyncio.Event().wait()

    first = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    follower = asyncio.create_task(flight.run("k", work))
    await asyncio.sleep(0)
    first.cancel()
    follower.cancel()

    results = await asyncio.gather(first, follower, return_exceptions=True)
    assert all(isinstance(r, asyncio.CancelledError) for r in results)
    assert calls == [1]
