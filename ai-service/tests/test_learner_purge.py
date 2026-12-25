"""Purging a deleted account, against a real mongod (skipped where none is installed)."""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient

from api.core.database import get_database
from api.routes import learner_data
from api.services import learner_purge

GONE = "11111111-1111-4111-8111-111111111111"
STAYS = "22222222-2222-4222-8222-222222222222"
KEY = "test-admin-key-0123456789"
API = Path(__file__).resolve().parents[1] / "api"

# Collections without a learner in them.
NOT_PERSONAL = {"stories"}

needs_mongod = pytest.mark.skipif(shutil.which("mongod") is None, reason="mongod not installed")


def test_every_collection_is_purged_or_known_to_hold_no_learner() -> None:
    used = set()
    for path in API.rglob("*.py"):
        used |= set(re.findall(r"\bdb\[[\"']([a-z_]+)[\"']\]", path.read_text()))
    unknown = used - set(learner_purge.USER_COLLECTIONS) - NOT_PERSONAL
    assert not unknown, f"add to USER_COLLECTIONS, or to NOT_PERSONAL if it holds no learner data: {sorted(unknown)}"


@pytest.fixture(scope="module")
def mongo_uri(tmp_path_factory):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        ["mongod", "--dbpath", str(tmp_path_factory.mktemp("mongo")), "--port", str(port), "--bind_ip", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.2)
    else:
        proc.kill()
        pytest.skip("mongod did not start")
    yield f"mongodb://127.0.0.1:{port}"
    proc.terminate()
    proc.wait(timeout=20)


@pytest_asyncio.fixture
async def db(mongo_uri, monkeypatch):
    monkeypatch.setattr(learner_purge, "_drop_cached", AsyncMock())
    client = AsyncIOMotorClient(mongo_uri)
    await client.drop_database("purge_test")
    database = client["purge_test"]
    for user in (GONE, STAYS):
        for name in learner_purge.USER_COLLECTIONS:
            await database[name].insert_one({"user_id": user, "session_id": f"s-{user}", "text": "private"})
        await database["chat_messages"].insert_one({"session_id": f"s-{user}", "text": "no user_id on this one"})
        await database["ai_interactions"].insert_one(
            {"observation_reconcile": {"observations": [{"user_id": user, "payload": {}}]}}
        )
    await database["lexi_sessions"].insert_one({"user_id": "demo_user"})
    yield database
    client.close()


@needs_mongod
@pytest.mark.asyncio
async def test_purge_removes_one_learner_everywhere_and_nobody_else(db):
    deleted = await learner_purge.purge(db, [GONE])
    assert deleted["chat_messages"] == deleted["ai_interactions"] == 2
    for name in await db.list_collection_names():
        docs = [str(d) async for d in db[name].find()]
        assert not [d for d in docs if GONE in d], f"{name} still holds the deleted learner"
        assert [d for d in docs if STAYS in d], f"{name} lost another learner"
    assert sum((await learner_purge.purge(db, [GONE])).values()) == 0


@needs_mongod
@pytest.mark.asyncio
async def test_owners_lists_accounts_only(db):
    assert await learner_purge.owners(db) == [GONE, STAYS]


@pytest.mark.asyncio
async def test_the_routes_need_the_internal_key(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", KEY)
    purge = AsyncMock(return_value={"lexi_messages": 3})
    monkeypatch.setattr(learner_purge, "purge", purge)
    app = FastAPI()
    app.include_router(learner_data.router)
    app.dependency_overrides[get_database] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        url = "/api/v1/internal/learner-data"
        assert (await client.post(f"{url}/purge", json={"user_ids": [GONE]})).status_code == 403
        assert (await client.get(f"{url}/owners")).status_code == 403
        purge.assert_not_awaited()
        headers = {"X-Admin-Api-Key": KEY}
        assert (await client.post(f"{url}/purge", json={"user_ids": []}, headers=headers)).status_code == 422
        ok = await client.post(f"{url}/purge", json={"user_ids": [GONE]}, headers=headers)
    assert ok.json() == {"deleted": {"lexi_messages": 3}}
