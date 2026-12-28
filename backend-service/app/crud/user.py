"""User CRUD — single place for all User table queries."""
from typing import Optional
from uuid import UUID

from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.public_profile import public_name, public_username, visible_to
from app.models.user import User

SEARCH_BATCH = 100
SEARCH_BATCHES = 10


class UserCRUD:
    @staticmethod
    async def get_by_id(db: AsyncSession, user_id: UUID | str) -> Optional[User]:
        result = await db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_email(db: AsyncSession, email: str) -> Optional[User]:
        result = await db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_username(db: AsyncSession, username: str) -> Optional[User]:
        result = await db.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    @staticmethod
    async def search(
        db: AsyncSession,
        query: str,
        viewer_id: UUID,
        limit: int = 20,
    ) -> list[User]:
        """A username taken from an email address does not match: it would confirm the address."""
        text = query.strip()
        wanted = text.lower()
        rows = (
            select(User)
            .where(
                visible_to(viewer_id),
                User.id != viewer_id,
                or_(
                    User.display_name.icontains(text, autoescape=True),
                    User.username.icontains(text, autoescape=True),
                ),
            )
            .order_by(User.total_xp.desc(), User.id)
            .limit(SEARCH_BATCH)
        )
        # Hidden matches must not use up the limit: a short answer would give them away.
        found: list[User] = []
        for batch in range(SEARCH_BATCHES):
            users = list(await db.scalars(rows.offset(batch * SEARCH_BATCH)))
            found += [u for u in users if wanted in public_name(u).lower() or wanted in public_username(u).lower()]
            if len(found) >= limit or len(users) < SEARCH_BATCH:
                break
        return found[:limit]
