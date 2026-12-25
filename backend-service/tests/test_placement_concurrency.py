"""Two placement submits at once: one first sitting, and neither certifies (Postgres row locks)."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.proficiency import (
    LevelAssessmentTest,
    UserLevelHistory,
    UserProficiencyProfile,
)
from app.models.user import User
from app.routes.proficiency import (
    PLACEMENT_QUESTIONS,
    PlacementSubmission,
    submit_placement_test,
)


class _MeetAtSittingCheck:
    """Holds each caller after the "sat before?" read until the other gets there too, or 1 s.

    Without the row locks both reach it and both see no sitting; with them the second
    waits on the lock, so the first gives up waiting and commits.
    """

    def __init__(self, session: AsyncSession, arrived: list, both: asyncio.Event) -> None:
        self._session = session
        self._arrived = arrived
        self._both = both

    def __getattr__(self, name: str):
        return getattr(self._session, name)

    async def scalar(self, *args, **kwargs):
        result = await self._session.scalar(*args, **kwargs)
        self._arrived.append(1)
        if len(self._arrived) >= 2:
            self._both.set()
        try:
            await asyncio.wait_for(self._both.wait(), timeout=1.0)
        except TimeoutError:
            pass
        return result


def _perfect() -> PlacementSubmission:
    return PlacementSubmission(
        answers=[
            {"question_id": q["id"], "selected_option": q["correct"]}
            for q in PLACEMENT_QUESTIONS
        ]
    )


async def test_simultaneous_first_sittings_serialise_and_never_certify(
    db_engine, db_session, test_user
):
    test_user.level = "A1"
    # An existing profile: creating one would serialise the two on its unique key.
    db_session.add(UserProficiencyProfile(user_id=test_user.id, assessed_level="A1"))
    await db_session.commit()
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    arrived: list = []
    both = asyncio.Event()

    async def one() -> dict:
        async with factory() as session:
            user = await session.get(User, test_user.id)
            return await submit_placement_test(
                _perfect(), _MeetAtSittingCheck(session, arrived, both), user
            )

    results = await asyncio.wait_for(asyncio.gather(one(), one()), timeout=30)

    assert all(r["level_verified"] is False for r in results)
    async with factory() as session:
        user = await session.get(User, test_user.id)
        assert user.level == "C2"
        assert user.certified_level is None
        types = (
            await session.execute(
                select(LevelAssessmentTest.test_type).where(
                    LevelAssessmentTest.user_id == test_user.id
                )
            )
        ).scalars().all()
        history = (
            await session.execute(
                select(UserLevelHistory.change_type)
                .join(
                    UserProficiencyProfile,
                    UserProficiencyProfile.id == UserLevelHistory.profile_id,
                )
                .where(UserProficiencyProfile.user_id == test_user.id)
            )
        ).scalars().all()
    assert sorted(types) == ["initial", "level_up"]
    assert history == ["initial"]
