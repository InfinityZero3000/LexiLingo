import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.services.level_service import total_xp_for_level
from scripts import recompute_ranks


async def _user(db, rank: str, level: int, cefr: str) -> uuid.UUID:
    name = uuid.uuid4().hex[:10]
    user = User(email=f"{name}@example.com", username=name, hashed_password="x",
                rank=rank, numeric_level=level, total_xp=total_xp_for_level(level),
                certified_level=cefr)
    db.add(user)
    await db.commit()
    return user.id


@pytest.mark.asyncio
async def test_reports_rises_and_writes_only_when_asked(db_session, db_engine, monkeypatch):
    monkeypatch.setattr(
        recompute_ranks, "AsyncSessionLocal",
        async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False),
    )
    rising = await _user(db_session, "bronze", 8, "B1")
    kept = await _user(db_session, "gold", 4, "C1")  # old formula's Gold, new rule says Silver

    report = await recompute_ranks.recompute(write=False)
    assert report[("bronze", "platinum")] == 1
    assert not any(before == "gold" for before, _ in report)
    db_session.expire_all()
    assert (await db_session.get(User, rising)).rank == "bronze"  # a report writes nothing

    await recompute_ranks.recompute(write=True)
    db_session.expire_all()
    ranks = dict((await db_session.execute(
        select(User.id, User.rank).where(User.id.in_([rising, kept]))
    )).all())
    assert ranks == {rising: "platinum", kept: "gold"}
