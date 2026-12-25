"""Row locks for read-check-write sequences.

Lock order everywhere: the user row first, then the child row (a sitting, a wallet,
an enrollment). Two paths that take them the other way round deadlock.
"""
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

ModelT = TypeVar("ModelT")


async def lock_users(db: AsyncSession, *user_ids: UUID) -> None:
    """In the order given (e.g. the learner, then the admin). NO KEY UPDATE, so audit and
    ledger rows that only reference a user do not wait for (or deadlock with) this lock."""
    for user_id in user_ids:
        await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


async def lock_row(
    db: AsyncSession, model: type[ModelT], pk: Any, *, key_share: bool = False
) -> ModelT | None:
    """The row re-read under SELECT ... FOR UPDATE (FOR NO KEY UPDATE with `key_share`),
    held until the transaction ends. For a user row use `lock_users`.

    `populate_existing` overwrites an instance already in the session, so a check made
    after the lock reads what the winner of a race committed, not a stale copy.
    SQLite ignores FOR UPDATE; its writes are serialised anyway.
    """
    primary_key = inspect(model).primary_key
    if len(primary_key) != 1:
        raise TypeError(f"lock_row needs a single-column primary key, {model.__name__} has {len(primary_key)}")
    return (
        await db.execute(
            select(model)
            .where(primary_key[0] == pk)
            .with_for_update(key_share=key_share)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
