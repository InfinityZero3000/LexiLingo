"""How a learner looks to another learner: the card in every list, and the profile page."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.learner_time import learner_clock
from app.core.public_profile import PUBLIC, public_name, public_username, visible_to
from app.core.refusal import refusal
from app.crud.gamification import SocialCRUD
from app.models.gamification import Achievement, UserAchievement
from app.models.notification import Notification
from app.models.progress import Streak
from app.models.user import User
from app.schemas.gamification import PublicBadge, PublicProfileResponse, UserSocialProfile
from app.services.rank_service import rank_for_user

RECENT_BADGES = 12


async def _streaks(db: AsyncSession, users: list[User]) -> dict[UUID, int]:
    rows = await db.scalars(select(Streak).where(Streak.user_id.in_([u.id for u in users])))
    by_user = {row.user_id: row for row in rows}
    return {
        user.id: learner_clock(user).streak_days(row.current_streak, row.last_activity_date)
        for user in users
        if (row := by_user.get(user.id)) is not None
    }


async def social_cards(db: AsyncSession, viewer_id: UUID, users: list[User]) -> list[UserSocialProfile]:
    """One card per user, in the given order. A private account someone still follows is only a name."""
    if not users:
        return []
    following = await SocialCRUD.get_following_ids(db, viewer_id, [u.id for u in users])
    open_ids = {u.id for u in users if u.profile_visibility == PUBLIC or u.id == viewer_id}
    streaks = await _streaks(db, [u for u in users if u.id in open_ids])
    return [
        UserSocialProfile(
            user_id=user.id,
            username=public_username(user),
            display_name=public_name(user),
            avatar_url=user.avatar_url,
            current_streak=streaks.get(user.id, 0),
            **({"total_xp": user.total_xp or 0, "league": user.rank} if user.id in open_ids else {}),
            is_following=user.id in following,
        )
        for user in users
    ]


async def visible_user(db: AsyncSession, viewer_id: UUID, user_id: UUID) -> User:
    """The account, or the same 404 for one that is private, closed or absent."""
    user = await db.scalar(select(User).where(User.id == user_id, visible_to(viewer_id)))
    if user is None:
        raise refusal(404, "This profile is private or no longer exists.", {"reason": "profile_unavailable"})
    return user


async def public_profile(db: AsyncSession, viewer_id: UUID, user_id: UUID) -> PublicProfileResponse:
    user = await visible_user(db, viewer_id, user_id)
    [card] = await social_cards(db, viewer_id, [user])
    followers = await SocialCRUD.count_followers(db, user.id, viewer_id)
    following = await SocialCRUD.count_following(db, user.id, viewer_id)
    unlocked = select(Achievement).join(UserAchievement, UserAchievement.achievement_id == Achievement.id).where(
        UserAchievement.user_id == user.id
    )
    badges = await db.scalars(
        unlocked.order_by(UserAchievement.unlocked_at.desc(), Achievement.id).limit(RECENT_BADGES)
    )
    return PublicProfileResponse(
        user_id=user.id,
        username=card.username,
        display_name=card.display_name,
        avatar_url=card.avatar_url,
        level=user.numeric_level or 1,
        rank=rank_for_user(user).rank.value,
        total_xp=card.total_xp,
        current_streak=card.current_streak,
        followers=followers or 0,
        following=following or 0,
        is_following=card.is_following,
        is_self=user.id == viewer_id,
        badges=[PublicBadge.model_validate(badge) for badge in badges],
        badge_count=await db.scalar(select(func.count()).select_from(unlocked.subquery())) or 0,
    )


async def notify_new_follower(db: AsyncSession, follower: User, target_id: UUID) -> None:
    """One inbox row per follower and target: following again does not announce it again."""
    name = public_name(follower)
    insert = (postgresql if db.get_bind().dialect.name == "postgresql" else sqlite).insert
    await db.execute(
        insert(Notification)
        .values(
            id=uuid4(),
            user_id=target_id,
            type="social",
            title="New Follower",
            body=f"{name} started following you",
            data={"follower_id": str(follower.id), "follower_username": name},
            dedupe_key=f"follow:{follower.id}",
            is_read=False,
            created_at=datetime.now(timezone.utc),
        )
        .on_conflict_do_nothing(
            index_elements=["user_id", "type", "dedupe_key"],
            index_where=Notification.dedupe_key.isnot(None),
        )
    )
    await db.commit()
