"""A write is committed before the client hears that it worked."""

import httpx
import pytest
from fastapi import Depends, FastAPI

from app.core import database


class _Session:
    def __init__(self, log: list[str], fails: bool) -> None:
        self.log, self.fails = log, fails

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def commit(self) -> None:
        self.log.append("commit")
        if self.fails:
            raise RuntimeError("the database went away")

    async def rollback(self) -> None:
        self.log.append("rollback")

    async def close(self) -> None:
        self.log.append("close")


async def _call(monkeypatch: pytest.MonkeyPatch, *, fails: bool) -> tuple[int, list[str]]:
    log: list[str] = []
    monkeypatch.setattr(database, "AsyncSessionLocal", lambda: _Session(log, fails))
    app = FastAPI()

    async def current_user(db: _Session = Depends(database.get_db, scope="function")) -> _Session:
        return db

    @app.post("/write")
    async def write(
        db: _Session = Depends(database.get_db, scope="function"), user: _Session = Depends(current_user)
    ) -> dict[str, bool]:
        assert user is db, "the user lookup and the route share one session"
        return {"ok": True}

    async def recorded(scope, receive, send):
        async def sending(message):
            log.append(message["type"])
            await send(message)

        await app(scope, receive, sending)

    transport = httpx.ASGITransport(app=recorded, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/write")
    return response.status_code, log


async def test_the_commit_comes_before_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    status, log = await _call(monkeypatch, fails=False)
    assert status == 200
    assert log.index("commit") < log.index("http.response.start")
    assert log.index("close") < log.index("http.response.start"), "a slow client must not hold a connection"


async def test_a_failed_commit_is_not_reported_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    status, log = await _call(monkeypatch, fails=True)
    assert status == 500
    assert "rollback" in log
