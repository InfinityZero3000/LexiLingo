"""
PostgreSQL Database Manager

Async SQLAlchemy setup following Repository pattern
"""

import logging
from typing import AsyncGenerator
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    AsyncEngine,
    create_async_engine,
    async_sessionmaker
)
from sqlalchemy.orm import Session, declarative_base
from sqlalchemy.pool import NullPool

from app.core.config import settings

logger = logging.getLogger(__name__)

# Base class for SQLAlchemy models
Base = declarative_base()

# SQLite does not support connection pooling — use NullPool instead.
_is_sqlite = settings.DATABASE_URL.startswith("sqlite")
_db_url = settings.async_database_url  # normalises postgres:// → postgresql+asyncpg://

if _is_sqlite:
    engine: AsyncEngine = create_async_engine(
        _db_url,
        echo=settings.DB_ECHO,
        hide_parameters=True,  # keeps bound values out of the text of a failed query
        poolclass=NullPool,
        connect_args={"timeout": 30},  # wait up to 30s for a locked DB
    )
else:
    engine: AsyncEngine = create_async_engine(
        _db_url,
        echo=settings.DB_ECHO,
        hide_parameters=True,  # keeps bound values out of the text of a failed query
        pool_size=settings.effective_pool_size,
        max_overflow=settings.effective_max_overflow,
        pool_recycle=1800,          # recycle connections every 30 min to avoid stale handles
        pool_timeout=30,            # wait up to 30s for a free connection before raising
        pool_pre_ping=True,         # verify connection health before checkout
        pool_use_lifo=True,         # reuse recently-returned connections (better cache locality)
        # Backstop for a transaction left open by a bug: it would block vacuum and migrations forever.
        connect_args={"server_settings": {"idle_in_transaction_session_timeout": "300000"}},
    )

# Session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """One session per request, committed when the route function returns.

    Always `Depends(get_db, scope="function")`: with the default scope the commit runs after the
    response has gone out, so a failed commit is reported as success and the client's next read
    can miss its own write. Both scopes in one request would also open two sessions.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@event.listens_for(Session, "after_flush")
def _remember_flush(session: Session, _context) -> None:
    session.info["wrote_in_transaction"] = True


@event.listens_for(Session, "after_transaction_end")
def _forget_flush(session: Session, transaction) -> None:
    if transaction.parent is None:
        session.info.pop("wrote_in_transaction", None)


async def release_read_transaction(db: AsyncSession) -> None:
    """End a finished read transaction so its connection goes back to the pool.

    A request's session otherwise keeps its connection until the dependency is torn down,
    i.e. through every Redis call, serialisation and queue wait after the last query. Under
    load that showed up as dozens of `idle in transaction` sessions while Postgres did
    nothing. Does nothing when the session holds unflushed changes, so it never commits
    work the caller has not finished: pending objects and already-flushed writes both count.
    """
    if (
        db.in_transaction()
        and not db.info.get("wrote_in_transaction")
        and not (db.new or db.dirty or db.deleted)
    ):
        await db.commit()


async def init_db():
    """
    Initialize database (create all tables).
    
    For production, use Alembic migrations instead.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Enable WAL mode for SQLite: allows concurrent reads during writes
        if _is_sqlite:
            await conn.execute(text("PRAGMA journal_mode=WAL"))
            await conn.execute(text("PRAGMA synchronous=NORMAL"))
    logger.info("Database tables created")


async def close_db():
    """Close database connections."""
    await engine.dispose()
    logger.info("Database connections closed")
