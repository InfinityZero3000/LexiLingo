"""Two requests creating the same per-user row at once must both succeed with one row."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.proficiency import UserProficiencyProfile
from app.models.reminder import UserReminderPreference
from app.models.user import User
from app.routes.reminders import _get_or_create_preferences
from app.services.cefr_level_service import get_or_create_profile


class _AfterFirstRead:
    """Holds each caller after its first SELECT until both have read, so both see 'no row'."""

    def __init__(self, session: AsyncSession, barrier: asyncio.Barrier) -> None:
        self._session = session
        self._barrier = barrier
        self._waited = False

    def __getattr__(self, name: str):
        return getattr(self._session, name)

    async def execute(self, *args, **kwargs):
        result = await self._session.execute(*args, **kwargs)
        if not self._waited:
            self._waited = True
            await self._barrier.wait()
        return result


async def _race(db_engine, user_id, create) -> None:
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    barrier = asyncio.Barrier(2)

    async def one() -> None:
        async with factory() as session:
            user = await session.get(User, user_id)
            await create(_AfterFirstRead(session, barrier), user)
            await session.commit()

    await asyncio.wait_for(asyncio.gather(one(), one()), timeout=20)


@pytest.mark.parametrize(
    ("create", "model"),
    [
        (get_or_create_profile, UserProficiencyProfile),
        (_get_or_create_preferences, UserReminderPreference),
    ],
)
async def test_concurrent_creation_yields_one_row(db_engine, test_user, create, model):
    await _race(db_engine, test_user.id, create)

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(model).where(model.user_id == test_user.id)
        )
    assert count == 1
