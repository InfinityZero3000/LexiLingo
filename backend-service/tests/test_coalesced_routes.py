"""The app's open-time duplicates reach the database once."""

import asyncio

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import get_db
from app.main import app


class _Statements:
    def __init__(self, engine):
        self.engine = engine.sync_engine
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *_):
        event.remove(self.engine, "before_cursor_execute", self._record)

    def _record(self, _c, _cur, statement, *_rest):
        self.sql.append(statement)


@pytest.mark.parametrize("path", ["/api/v1/progress/weekly", "/api/v1/progress/streak", "/api/v1/users/me/level-full"])
async def test_three_concurrent_reads_cost_one(async_client, auth_headers, db_session, path):
    factory = async_sessionmaker(db_session.bind, class_=AsyncSession, expire_on_commit=False)

    async def one_session_per_request():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = one_session_per_request  # the shared test session cannot run concurrent requests
    await async_client.get(path, headers=auth_headers)  # warm imports, first-use queries
    with _Statements(db_session.bind) as single:
        one = await async_client.get(path, headers=auth_headers)
    with _Statements(db_session.bind) as triple:
        answers = await asyncio.gather(*(async_client.get(path, headers=auth_headers) for _ in range(3)))

    assert one.status_code == 200 and all(a.status_code == 200 for a in answers)
    assert all(a.json()["data"] == one.json()["data"] for a in answers)
    assert len(triple.sql) <= len(single.sql) + 2, (len(single.sql), len(triple.sql))
