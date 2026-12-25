"""Row locks for read-check-write sequences."""
from typing import Any, TypeVar

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

ModelT = TypeVar("ModelT")


async def lock_row(db: AsyncSession, model: type[ModelT], pk: Any) -> ModelT | None:
    """The row re-read under SELECT ... FOR UPDATE, held until the transaction ends.

    `populate_existing` overwrites an instance already in the session, so a check made
    after the lock reads what the winner of a race committed, not a stale copy.
    SQLite ignores FOR UPDATE; its writes are serialised anyway.
    """
    column = inspect(model).primary_key[0]
    return (
        await db.execute(
            select(model)
            .where(column == pk)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
