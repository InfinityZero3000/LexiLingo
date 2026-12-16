"""Exercise the production migration on a legacy PostgreSQL table."""

from pathlib import Path
from runpy import run_path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


def _upgrade(connection):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/d72e819bc3a4_one_active_lesson_attempt.py"
    with Operations.context(MigrationContext.configure(connection)):
        run_path(str(path))["upgrade"]()


@pytest.mark.asyncio
async def test_migration_preserves_history_and_enforces_one_open_attempt(db_engine):
    async with db_engine.connect() as connection:
        await connection.execute(text("""
            CREATE TEMP TABLE lesson_attempts (
                id int PRIMARY KEY, user_id int, lesson_id int, lives_remaining int,
                started_at timestamptz, finished_at timestamptz, passed boolean
            ) ON COMMIT DROP
        """))
        await connection.execute(text("""
            INSERT INTO lesson_attempts VALUES
            (1, 1, 1, 2, '2026-01-01', NULL, false),
            (2, 1, 1, 1, '2026-01-02', NULL, false),
            (3, 1, 1, 0, '2026-01-03', NULL, false),
            (4, 2, 1, 2, '2026-01-01', NULL, false),
            (5, 1, 2, 2, '2026-01-01', NULL, false),
            (6, 1, 1, 1, '2025-12-01', '2025-12-02', true),
            (7, 3, 1, 2, '2026-01-04', NULL, false),
            (8, 3, 1, 1, '2026-01-04', NULL, false)
        """))
        await connection.run_sync(_upgrade)
        rows = await connection.execute(text(
            "SELECT id, finished_at IS NULL, passed FROM lesson_attempts ORDER BY id"
        ))
        assert rows.all() == [
            (1, False, False), (2, True, False), (3, False, False),
            (4, True, False), (5, True, False), (6, False, True),
            (7, False, False), (8, True, False),
        ]
        # The partial index must still allow a completed historical attempt
        # alongside the one open attempt for the same learner and lesson.
        await connection.execute(text(
            "INSERT INTO lesson_attempts (id, user_id, lesson_id, finished_at, passed) "
            "VALUES (9, 1, 1, '2026-01-05', true)"
        ))
        with pytest.raises(IntegrityError, match="uq_lesson_attempts_active"):
            await connection.execute(text(
                "INSERT INTO lesson_attempts (id, user_id, lesson_id) VALUES (10, 1, 1)"
            ))
