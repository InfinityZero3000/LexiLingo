"""Upgrade a legacy vocabulary schema without deleting or granting trust."""
from pathlib import Path
from runpy import run_path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


@pytest.mark.asyncio
async def test_discovery_migration_preserves_legacy_words_and_enforces_daily_uniqueness(db_engine):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/e84ac92f01b5_vocabulary_discovery.py"
    async with db_engine.connect() as connection:
        await connection.execute(text("CREATE SCHEMA discovery_migration_test"))
        await connection.execute(text("SET LOCAL search_path TO discovery_migration_test"))
        await connection.execute(text("CREATE TABLE users (id uuid PRIMARY KEY)"))
        await connection.execute(text("CREATE TABLE vocabulary_items (id uuid PRIMARY KEY, word varchar(255) NOT NULL, difficulty_level varchar(2), usage_frequency integer NOT NULL DEFAULT 0)"))
        await connection.execute(text("INSERT INTO users VALUES ('00000000-0000-0000-0000-000000000001')"))
        await connection.execute(text("INSERT INTO vocabulary_items (id, word) VALUES ('00000000-0000-0000-0000-000000000002', '  Test   WORD  ')"))
        def upgrade(sync):
            with Operations.context(MigrationContext.configure(sync)):
                run_path(str(path))["upgrade"]()
        await connection.run_sync(upgrade)
        row = (await connection.execute(text("SELECT word, normalized_word, content_status, cefr_source FROM vocabulary_items"))).one()
        assert row == ("  Test   WORD  ", "test word", "unverified", "unverified")
        statement = text("""INSERT INTO vocabulary_daily_words (user_id, utc_date, vocabulary_id, created_at)
            VALUES ('00000000-0000-0000-0000-000000000001', '2026-12-15',
                    '00000000-0000-0000-0000-000000000002', '2026-12-15')""")
        await connection.execute(statement)
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(statement)
        def downgrade(sync):
            with Operations.context(MigrationContext.configure(sync)):
                run_path(str(path))["downgrade"]()
        await connection.run_sync(downgrade)
        assert await connection.scalar(text("SELECT word FROM vocabulary_items")) == "  Test   WORD  "
        await connection.rollback()
