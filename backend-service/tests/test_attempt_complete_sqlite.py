"""Run completion reward regressions with real SQLite fixtures."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.database import Base
from tests.test_attempt_complete_projections import (
    test_achievement_completion_aggregates_count_failed_quizzes,
    test_completion_keeps_fresh_xp_pass_and_perfect_quiz_pass,
    test_multiplier_uses_only_active_unexpired_double_xp,
)


@pytest.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield engine
    finally:
        await engine.dispose()
