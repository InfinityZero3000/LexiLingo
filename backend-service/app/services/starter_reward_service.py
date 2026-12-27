"""New learner starter reward orchestration."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.notification import Notification
from app.models.reward_grant import UserRewardGrant
from app.models.user import User, UserDevice
from app.services.push_copy import starter_reward_copy
from app.services.push_devices import push_allowed_clause


class StarterRewardService:
    reward_key = "new_user_starter_gems_v1"
    gems_awarded = 100

    @classmethod
    async def grant_new_user_reward(
        cls,
        db: AsyncSession,
        user_id: UUID,
    ) -> UserRewardGrant:
        """Grant the starter reward, committing the session and invalidating
        the wallet cache. Callers must add all other pending session state
        (e.g. the new User row) before calling this — it commits everything
        currently pending, not just the reward."""
        result = await db.execute(
            select(UserRewardGrant).where(
                UserRewardGrant.user_id == user_id,
                UserRewardGrant.reward_key == cls.reward_key,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

        grant = UserRewardGrant(
            user_id=user_id,
            reward_key=cls.reward_key,
            gems_awarded=cls.gems_awarded,
        )
        try:
            async with db.begin_nested():
                db.add(grant)
                await db.flush()
        except IntegrityError:
            result = await db.execute(
                select(UserRewardGrant).where(
                    UserRewardGrant.user_id == user_id,
                    UserRewardGrant.reward_key == cls.reward_key,
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                return existing
            raise

        # The app shows this row in its own UI language by type; the stored text
        # is for anything else that reads it. At sign-up the native language is
        # usually still the default.
        native_language = (
            await db.execute(select(User.native_language).where(User.id == user_id))
        ).scalar_one_or_none()
        title, body = starter_reward_copy(native_language, cls.gems_awarded)
        db.add(
            Notification(
                user_id=user_id,
                title=title,
                body=body,
                type="starter_reward",
                data={
                    "reward_key": cls.reward_key,
                    "gems": cls.gems_awarded,
                    "route": "/",
                },
            )
        )
        await WalletCRUD.add_gems(
            db,
            user_id,
            cls.gems_awarded,
            source="new_user_starter_reward",
            description="New learner starter gift",
            commit=True,
        )
        return grant

    @classmethod
    async def get_pending(
        cls,
        db: AsyncSession,
        user_id: UUID,
    ) -> UserRewardGrant | None:
        result = await db.execute(
            select(UserRewardGrant).where(
                UserRewardGrant.user_id == user_id,
                UserRewardGrant.reward_key == cls.reward_key,
                UserRewardGrant.popup_seen_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def mark_seen(
        cls,
        db: AsyncSession,
        user_id: UUID,
    ) -> UserRewardGrant | None:
        result = await db.execute(
            select(UserRewardGrant).where(
                UserRewardGrant.user_id == user_id,
                UserRewardGrant.reward_key == cls.reward_key,
            )
        )
        grant = result.scalar_one_or_none()
        if grant and grant.popup_seen_at is None:
            grant.popup_seen_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(grant)
        return grant

    @classmethod
    async def deliver_pending_push(
        cls,
        db: AsyncSession,
        user_id: UUID,
        tokens: list[str] | None = None,
        lang: str | None = None,
    ) -> bool:
        result = await db.execute(
            select(UserRewardGrant).where(
                UserRewardGrant.user_id == user_id,
                UserRewardGrant.reward_key == cls.reward_key,
                UserRewardGrant.push_sent_at.is_(None),
            )
        )
        grant = result.scalar_one_or_none()
        if not grant:
            return False
        if await db.scalar(select(User.id).where(User.id == user_id, push_allowed_clause())) is None:
            return False

        clean_tokens = [token for token in (tokens or []) if token]
        if not clean_tokens:
            token_result = await db.execute(
                select(UserDevice.fcm_token).where(
                    UserDevice.user_id == user_id,
                    UserDevice.fcm_token.is_not(None),
                )
            )
            clean_tokens = [
                token for token in token_result.scalars().all() if token
            ]
        if not clean_tokens:
            return False

        from app.services.push_notification_service import (
            PushNotificationService,
        )

        grant_id, gems, reward_key = grant.id, grant.gems_awarded, grant.reward_key
        # Claim before sending: the send runs after the request, so two registrations can
        # overlap, and only the one whose UPDATE matches a still-pending row may send.
        claimed = await db.execute(
            update(UserRewardGrant)
            .where(UserRewardGrant.id == grant_id, UserRewardGrant.push_sent_at.is_(None))
            .values(push_sent_at=datetime.now(timezone.utc))
        )
        await db.commit()
        if claimed.rowcount != 1:
            return False

        title, body = starter_reward_copy(lang, gems)
        delivered = False
        try:
            delivered = await PushNotificationService().send_starter_reward(
                tokens=clean_tokens,
                gems=gems,
                reward_key=reward_key,
                title=title,
                body=body,
            )
        finally:
            if not delivered:
                await db.execute(
                    update(UserRewardGrant)
                    .where(UserRewardGrant.id == grant_id)
                    .values(push_sent_at=None)
                )
                await db.commit()
        return delivered
