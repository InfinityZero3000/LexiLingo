"""FSRS review reminder orchestration service."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.learner_time import learner_clock, next_local_time
from app.core.real_users import real_user_clause
from app.models.notification import Notification
from app.models.reminder import ReminderDelivery, UserReminderPreference
from app.models.user import User, UserDevice
from app.services.email_service import EmailService, SendOutcome, SendStatus
from app.services.fsrs_scheduler_service import FSRSSchedulerService
from app.services.push_copy import review_reminder_copy
from app.services.push_notification_service import PushNotificationService

logger = logging.getLogger(__name__)


@dataclass
class ReminderProcessResult:
    processed: int = 0
    sent: int = 0
    skipped: int = 0
    failed: int = 0
    dry_run: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "processed": self.processed,
            "sent": self.sent,
            "skipped": self.skipped,
            "failed": self.failed,
            "dry_run": self.dry_run,
        }


@dataclass
class _Outgoing:
    """One claimed delivery, as plain values: the session has moved on when it is sent."""

    delivery_id: UUID
    user_id: UUID
    channel: str
    due_count: int
    tokens: list[str] = field(default_factory=list)
    title: str = ""
    body: str = ""
    to_email: str = ""
    display_name: str = ""
    lang: str | None = None
    previous_sent_at: datetime | None = None


class ReminderService:
    """Coordinates due checks, dedupe, notifications, push, and email."""

    def __init__(
        self,
        *,
        fsrs_scheduler: FSRSSchedulerService | None = None,
        push_service: PushNotificationService | None = None,
        email_service: type[EmailService] = EmailService,
    ) -> None:
        self.fsrs_scheduler = fsrs_scheduler or FSRSSchedulerService()
        self.push_service = push_service or PushNotificationService()
        self.email_service = email_service

    def build_dedupe_key(
        self,
        *,
        user_id: UUID,
        channel: str,
        local_date: str,
    ) -> str:
        return f"vocabulary_review:{user_id}:{local_date}:{channel}"

    @staticmethod
    def _is_stale(next_check_at: datetime, now_utc: datetime) -> bool:
        """True when the worker was down so long that sending now would be mistimed."""
        if next_check_at.tzinfo is None:
            next_check_at = next_check_at.replace(tzinfo=timezone.utc)
        return now_utc - next_check_at > timedelta(minutes=settings.REMINDER_MAX_LATENESS_MINUTES)

    async def scan_due_preferences(
        self,
        db: AsyncSession,
        *,
        now_utc: datetime | None = None,
        limit: int | None = None,
    ) -> dict:
        """Process enabled preferences whose reminder time is due."""
        if not settings.REMINDERS_ENABLED:
            return {
                "processed": 0,
                "sent": 0,
                "skipped": 0,
                "failed": 0,
                "dry_run": 0,
                "reason": "disabled",
            }

        now_utc = now_utc or datetime.now(timezone.utc)
        due = await db.execute(
            select(UserReminderPreference.user_id)
            .where(
                *self._due(now_utc),
                UserReminderPreference.user_id.in_(select(User.id).where(real_user_clause())),
            )
            .order_by(UserReminderPreference.next_check_at)
            .limit(limit or settings.REMINDER_SCAN_BATCH_SIZE)
        )
        user_ids = list(due.scalars())
        await db.commit()

        totals = ReminderProcessResult()
        for user_id in user_ids:
            try:
                planned = await self._claim(db, user_id=user_id, now_utc=now_utc)
            except Exception:
                logger.exception("Reminder processing failed for user %s", user_id)
                await db.rollback()
                await self._skip_to_next_slot(db, user_id=user_id, now_utc=now_utc)
                planned = ["failed"]
            if planned is None:  # another worker has it
                continue
            totals.processed += 1
            for item in planned or ["skipped"]:
                self._accumulate_status(
                    totals, item if isinstance(item, str) else await self._send(db, item, now_utc)
                )
        return totals.to_dict()

    @staticmethod
    def _due(now_utc: datetime) -> tuple:
        return UserReminderPreference.enabled.is_(True), UserReminderPreference.next_check_at <= now_utc

    async def _claim(
        self, db: AsyncSession, *, user_id: UUID, now_utc: datetime
    ) -> list[_Outgoing | str] | None:
        """Decide what this learner gets and commit it, next slot included, before anything leaves.

        A worker that dies while sending leaves a `queued` delivery: that reminder may be lost,
        never sent twice. None means another worker holds or has handled the row."""
        preference = await db.scalar(
            select(UserReminderPreference)
            .where(UserReminderPreference.user_id == user_id, *self._due(now_utc))
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if preference is None:
            await db.rollback()
            return None
        user = await self._get_user(db, user_id)
        clock = learner_clock(user, now_utc)
        stale = self._is_stale(preference.next_check_at, now_utc)
        preference.next_check_at = next_local_time(preference.reminder_time_local, clock.current, now_utc)

        planned: list[_Outgoing | str] = []
        if user.is_active and not stale:
            due_count = await self.fsrs_scheduler.count_due_vocabulary(db, user_id=user_id, now=now_utc)
            if due_count >= preference.min_due_count:
                for channel in self._channels(user, preference, now_utc):
                    planned.append(
                        await self._plan(
                            db, user=user, preference=preference, channel=channel, due_count=due_count,
                            local_date=clock.today.isoformat(), now_utc=now_utc,
                        )
                    )
        await db.commit()
        return planned

    @staticmethod
    def _channels(user: User, preference: UserReminderPreference, now_utc: datetime) -> list[str]:
        channels = ["push"] if preference.push_enabled else []
        last = preference.last_email_sent_at
        # An address nobody confirmed may belong to someone else.
        if preference.email_enabled and user.is_verified and not (
            last and now_utc - last < timedelta(days=preference.email_cadence_days)
        ):
            channels.append("email")
        return channels

    async def _plan(
        self, db: AsyncSession, *, user: User, preference: UserReminderPreference, channel: str,
        due_count: int, local_date: str, now_utc: datetime,
    ) -> _Outgoing | str:
        dedupe_key = self.build_dedupe_key(user_id=user.id, channel=channel, local_date=local_date)
        if await self._delivery_exists(db, dedupe_key=dedupe_key):
            return "duplicate"
        delivery = await self._create_delivery(
            db, preference=preference, channel=channel, due_count=due_count, dedupe_key=dedupe_key, now_utc=now_utc
        )
        if settings.REMINDER_DRY_RUN:
            delivery.status = "dry_run"
            return "dry_run"
        if channel == "email":
            # With the claim, so a worker that dies after sending still starts the cadence.
            previous, preference.last_email_sent_at = preference.last_email_sent_at, now_utc
            return _Outgoing(
                delivery.id, user.id, channel, due_count,
                to_email=user.email, display_name=user.display_name or user.username, lang=user.native_language,
                previous_sent_at=previous,
            )
        title, body = await self._push_title_body(db, user=user, due_count=due_count, now_utc=now_utc)
        db.add(
            Notification(
                user_id=user.id,
                title=title,
                body=body,
                type="vocabulary_review_reminder",
                data={"route": settings.REMINDER_REVIEW_ROUTE, "due_count": due_count},
            )
        )
        tokens = await self._get_fcm_tokens(db, user.id)
        return _Outgoing(delivery.id, user.id, channel, due_count, tokens=tokens, title=title, body=body)

    async def _send(self, db: AsyncSession, item: _Outgoing, now_utc: datetime) -> str:
        """Outside any transaction; then record how it went."""
        error = None
        try:
            if item.channel == "push":
                sent = await self.push_service.send_review_reminder(
                    tokens=item.tokens,
                    due_count=item.due_count,
                    title=item.title,
                    body=item.body,
                    data={"route": settings.REMINDER_REVIEW_ROUTE, "due_count": str(item.due_count)},
                )
                status = "sent" if sent else "skipped"
                error = None if sent else "No push token or FCM unavailable"
            else:
                sent = await self.email_service.send_vocabulary_review_reminder_email(
                    to_email=item.to_email,
                    display_name=item.display_name,
                    due_count=item.due_count,
                    lang=item.lang,
                )
                unknown = isinstance(sent, SendOutcome) and sent.status is SendStatus.UNKNOWN
                status = "sent" if sent else "unknown" if unknown else "failed"
                error = None if sent else "SMTP unavailable or send failed"
        except Exception as exc:
            logger.exception("Reminder %s failed for user %s", item.channel, item.user_id)
            status, error = "failed", type(exc).__name__
        sent_at = now_utc if status == "sent" else None
        await db.execute(
            update(ReminderDelivery)
            .where(ReminderDelivery.id == item.delivery_id)
            .values(status=status, error=error, sent_at=sent_at)
        )
        # An email counts from its claim; a definite failure gives the cadence back.
        if sent_at is not None or (item.channel == "email" and status == "failed"):
            await db.execute(
                update(UserReminderPreference)
                .where(UserReminderPreference.user_id == item.user_id)
                .values({f"last_{item.channel}_sent_at": sent_at or item.previous_sent_at})
            )
        await db.commit()
        return status

    async def _skip_to_next_slot(self, db: AsyncSession, *, user_id: UUID, now_utc: datetime) -> None:
        """A learner whose reminder cannot be built must not be retried every scan."""
        preference = await db.get(UserReminderPreference, user_id, populate_existing=True)
        user = await self._get_user(db, user_id)
        if preference is None or user is None:
            return
        zone = learner_clock(user, now_utc).current
        preference.next_check_at = next_local_time(preference.reminder_time_local, zone, now_utc)
        await db.commit()

    async def _get_user(self, db: AsyncSession, user_id: UUID) -> User | None:
        result = await db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def _delivery_exists(
        self,
        db: AsyncSession,
        *,
        dedupe_key: str,
    ) -> bool:
        result = await db.execute(
            select(ReminderDelivery.id).where(ReminderDelivery.dedupe_key == dedupe_key)
        )
        return result.scalar_one_or_none() is not None

    async def _create_delivery(
        self,
        db: AsyncSession,
        *,
        preference: UserReminderPreference,
        channel: str,
        due_count: int,
        dedupe_key: str,
        now_utc: datetime,
    ) -> ReminderDelivery:
        delivery = ReminderDelivery(
            user_id=preference.user_id,
            channel=channel,
            status="queued",
            due_count=due_count,
            dedupe_key=dedupe_key,
            scheduled_for=now_utc,
            data={
                "route": settings.REMINDER_REVIEW_ROUTE,
                "reminder_time_local": preference.reminder_time_local,
            },
        )
        db.add(delivery)
        await db.flush()
        return delivery

    async def _push_title_body(
        self,
        db: AsyncSession,
        *,
        user: User,
        due_count: int,
        now_utc: datetime,
    ) -> tuple[str, str]:
        words = await self.fsrs_scheduler.due_words(db, user_id=user.id, now=now_utc)
        return review_reminder_copy(user.native_language, due_count, words)

    async def _get_fcm_tokens(self, db: AsyncSession, user_id: UUID) -> list[str]:
        result = await db.execute(
            select(UserDevice.fcm_token).where(
                and_(
                    UserDevice.user_id == user_id,
                    UserDevice.fcm_token.is_not(None),
                )
            )
        )
        return [token for token in result.scalars().all() if token]

    def _accumulate_status(self, result: ReminderProcessResult, status: str) -> None:
        if status == "sent":
            result.sent += 1
        elif status == "dry_run":
            result.dry_run += 1
        elif status == "failed":
            result.failed += 1
        else:
            result.skipped += 1
