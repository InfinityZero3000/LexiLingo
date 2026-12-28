"""Activation, streak-at-risk and weekly-summary nudges, deduped by a notifications row."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, delete, exists, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.core.learner_time import clock_from_columns
from app.core.real_users import real_user_clause
from app.models.games import XPTransaction
from app.models.notification import Notification
from app.models.progress import DailyActivity, LessonCompletion, Streak, UserProgress
from app.models.reminder import UserReminderPreference
from app.models.user import User, UserDevice
from app.services.email_service import EmailService, SendOutcome, SendStatus, is_undeliverable
from app.services.push_copy import nudge_copy
from app.services.push_devices import push_allowed_clause
from app.services.push_notification_service import PushNotificationService

logger = logging.getLogger(__name__)

D1 = "nurture_d1"
D3 = "nurture_d3"
STREAK_RISK = "streak_risk_email"
STREAK_RISK_PUSH = "streak_risk_push"
WEEKLY = "weekly_summary"

# Age of the account, in hours, in which each activation nudge is due.
_ACTIVATION_WINDOWS = {D1: (24, 48), D3: (72, 96)}


@dataclass(frozen=True)
class Recipient:
    user_id: uuid.UUID
    email: str
    display_name: str | None
    period: str
    streak_days: int = 0
    xp: int = 0
    words: int = 0
    # The learner's native language: the push and inbox copy are written in it.
    lang: str | None = None


def _eligible_user():
    # Aliased: the streak query joins the same table, and a correlated EXISTS
    # on it would lose its FROM to that join.
    optout = aliased(UserReminderPreference)
    return (
        User.is_active.is_(True),
        User.is_verified.is_(True),
        real_user_clause(),
        ~exists().where(optout.user_id == User.id, optout.nurture_emails_enabled.is_(False)),
    )


def _can_push():
    return and_(
        exists().where(UserDevice.user_id == User.id, UserDevice.fcm_token.isnot(None)),
        push_allowed_clause(),
    )


def _zone(name: str | None) -> ZoneInfo:
    for candidate in (name, settings.REMINDER_DEFAULT_TIMEZONE):
        try:
            return ZoneInfo(candidate or "")
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return ZoneInfo("UTC")


def _link(route: str) -> str:
    return f"{settings.APP_PUBLIC_URL.rstrip('/')}{route}"


async def _already_sent(
    db: AsyncSession, user_ids: list[uuid.UUID], kind: str, period: str
) -> set[uuid.UUID]:
    if not user_ids:
        return set()
    rows = await db.execute(
        select(Notification.user_id).where(
            Notification.user_id.in_(user_ids),
            Notification.type == kind,
            Notification.dedupe_key == period,
        )
    )
    return set(rows.scalars())


async def select_activation(db: AsyncSession, kind: str, now: datetime) -> list[Recipient]:
    low, high = _ACTIVATION_WINDOWS[kind]
    rows = (
        await db.execute(
            select(User.id, User.email, User.display_name, User.native_language)
            .where(
                *_eligible_user(),
                User.created_at <= now - timedelta(hours=low),
                User.created_at > now - timedelta(hours=high),
                ~exists().where(
                    UserProgress.user_id == User.id, UserProgress.status == "completed"
                ),
                ~exists().where(LessonCompletion.user_id == User.id),
            )
            .order_by(User.created_at)
        )
    ).all()
    rows = [r for r in rows if not is_undeliverable(r.email)]
    done = await _already_sent(db, [r.id for r in rows], kind, kind)
    return [
        Recipient(r.id, r.email, r.display_name, kind, lang=r.native_language)
        for r in rows
        if r.id not in done
    ]


async def select_streak_risk(
    db: AsyncSession, now: datetime, *, push: bool = False
) -> list[Recipient]:
    """Live streaks that end tonight, in the learner's own evening.

    Learners with a device and push on get the push, the others the email; the email opt-out
    and address rules do not apply to the push.
    """
    kind = STREAK_RISK_PUSH if push else STREAK_RISK
    audience = (User.is_active.is_(True), real_user_clause(), _can_push()) if push else (*_eligible_user(), ~_can_push())
    # A loose prefilter on stored dates; the learner's own calendar decides below.
    utc_today = now.astimezone(timezone.utc).date()
    rows = (
        await db.execute(
            select(
                User.id,
                User.email,
                User.display_name,
                User.native_language,
                User.timezone,
                User.previous_timezone,
                User.timezone_effective_at,
                Streak.current_streak,
                Streak.last_activity_date,
            )
            .join(Streak, Streak.user_id == User.id)
            .where(
                *audience,
                Streak.current_streak > 0,
                Streak.last_activity_date >= utc_today - timedelta(days=3),
            )
        )
    ).all()

    due: list[tuple] = []
    for row in rows:
        clock = clock_from_columns(row.timezone, row.previous_timezone, row.timezone_effective_at, now)
        local = now.astimezone(_zone(clock.zone_now))
        if local.hour != settings.NURTURE_STREAK_LOCAL_HOUR or (
            not push and is_undeliverable(row.email)
        ):
            continue
        today = clock.today
        # Alive and not yet fed in the learner's own day.
        if clock.as_day(row.last_activity_date) != today - timedelta(days=1):
            continue
        due.append((row, today.isoformat(), clock.bounds(today)[0]))

    out: list[Recipient] = []
    for row, period, midnight_utc in due:
        # Any XP since the learner's day began also counts as practice.
        practised = await db.scalar(
            select(XPTransaction.id)
            .where(XPTransaction.user_id == row.id, XPTransaction.created_at >= midnight_utc)
            .limit(1)
        )
        if not practised:
            out.append(
                Recipient(
                    row.id,
                    row.email,
                    row.display_name,
                    period,
                    streak_days=row.current_streak,
                    lang=row.native_language,
                )
            )
    sent = {
        (uid, key)
        for uid, key in (
            await db.execute(
                select(Notification.user_id, Notification.dedupe_key).where(
                    Notification.type == kind,
                    Notification.user_id.in_([r.user_id for r in out] or [None]),
                )
            )
        ).all()
    }
    return [r for r in out if (r.user_id, r.period) not in sent]


def weekly_sunday(local: datetime) -> date | None:
    """The Sunday whose week is due at this local time: Sunday evening and Monday, in waking hours."""
    if not 8 <= local.hour < 21:
        return None
    if local.weekday() == 6 and local.hour >= settings.NURTURE_WEEKLY_LOCAL_HOUR:
        return local.date()
    return local.date() - timedelta(days=1) if local.weekday() == 0 else None


async def select_weekly(db: AsyncSession, now: datetime) -> list[Recipient]:
    due = [r for sunday in weekly_candidates(now) for r in await _select_week(db, now, sunday)]
    # Shuffled per week: the daily budget would otherwise serve the same first ids every time.
    return sorted(due, key=lambda r: hashlib.sha256(f"{r.period}:{r.user_id}".encode()).digest())


def weekly_candidates(now: datetime) -> list[date]:
    """Every Sunday that is due somewhere on Earth at this instant (at most one)."""
    offsets = (timezone(timedelta(hours=h)) for h in range(-12, 15))
    return sorted({s for tz in offsets if (s := weekly_sunday(now.astimezone(tz))) is not None})


async def _select_week(db: AsyncSession, now: datetime, sunday: date) -> list[Recipient]:
    year, week, _ = sunday.isocalendar()
    period = f"{year}-W{week:02d}"
    this_week = DailyActivity.activity_date.between(sunday - timedelta(days=6), sunday)
    rows = (
        await db.execute(
            select(
                User.id,
                User.email,
                User.display_name,
                User.native_language,
                func.coalesce(
                    select(func.sum(DailyActivity.xp_earned))
                    .where(DailyActivity.user_id == User.id, this_week)
                    .scalar_subquery(),
                    0,
                ).label("xp"),
                func.coalesce(
                    select(func.sum(DailyActivity.vocabulary_reviewed))
                    .where(DailyActivity.user_id == User.id, this_week)
                    .scalar_subquery(),
                    0,
                ).label("words"),
                func.coalesce(
                    select(Streak.current_streak).where(Streak.user_id == User.id).scalar_subquery(), 0
                ).label("streak"),
                select(Streak.last_activity_date)
                .where(Streak.user_id == User.id)
                .scalar_subquery()
                .label("streak_last_day"),
                User.timezone,
                User.previous_timezone,
                User.timezone_effective_at,
            )
            .where(
                *_eligible_user(),
                exists().where(
                    DailyActivity.user_id == User.id,
                    DailyActivity.activity_date >= sunday - timedelta(days=14),
                ),
            )
        )
    ).all()
    clocks = {
        r.id: clock_from_columns(r.timezone, r.previous_timezone, r.timezone_effective_at, now)
        for r in rows
        if not is_undeliverable(r.email)
    }
    rows = [r for r in rows if r.id in clocks and weekly_sunday(clocks[r.id].local_now) == sunday]
    done = await _already_sent(db, [r.id for r in rows], WEEKLY, period)
    return [
        Recipient(
            r.id,
            r.email,
            r.display_name,
            period,
            streak_days=clocks[r.id].streak_days(r.streak, r.streak_last_day),
            xp=r.xp,
            words=r.words,
            lang=r.native_language,
        )
        for r in rows
        if r.id not in done
    ]


async def _claim(
    db: AsyncSession, recipient: Recipient, kind: str, title: str, body: str, route: str
) -> bool:
    """Insert the inbox row; False when this (user, type, period) already has one."""
    dialect = db.get_bind().dialect.name
    insert = (postgresql if dialect == "postgresql" else sqlite).insert
    statement = (
        insert(Notification)
        .values(
            id=uuid.uuid4(),
            user_id=recipient.user_id,
            type=kind,
            title=title,
            body=body,
            data={"route": route, "period": recipient.period},
            dedupe_key=recipient.period,
            is_read=False,
            created_at=datetime.now(timezone.utc),
        )
        .on_conflict_do_nothing(
            index_elements=["user_id", "type", "dedupe_key"],
            index_where=Notification.dedupe_key.isnot(None),
        )
        .returning(Notification.id)
    )
    claimed = (await db.execute(statement)).scalar_one_or_none() is not None
    await db.commit()
    return claimed


async def _release(db: AsyncSession, recipient: Recipient, kind: str) -> None:
    await db.execute(
        delete(Notification).where(
            Notification.user_id == recipient.user_id,
            Notification.type == kind,
            Notification.dedupe_key == recipient.period,
        )
    )
    await db.commit()


async def _tokens(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    rows = await db.execute(
        select(UserDevice.fcm_token)
        .join(User, User.id == UserDevice.user_id)
        .where(User.id == user_id, UserDevice.fcm_token.isnot(None), push_allowed_clause())
    )
    return [t for t in rows.scalars() if t]


_NURTURE_KINDS = (D1, D3, STREAK_RISK, WEEKLY)
# The weekly summary can wait a day; the others are about today, so it may take half the budget at most.
WEEKLY_BUDGET_SHARE = 0.5


async def _sent_today(db: AsyncSession, kinds: tuple[str, ...] = _NURTURE_KINDS) -> int:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        await db.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.type.in_(kinds), Notification.created_at >= start)
        )
    ).scalar_one()


def _may_have_arrived(outcome: object) -> bool:
    return isinstance(outcome, SendOutcome) and outcome.status is SendStatus.UNKNOWN


async def _deliver(
    db: AsyncSession,
    recipients: list[Recipient],
    kind: str,
    copy,
    route: str,
    send,
) -> dict[str, int]:
    """Claim, send, and give the claim back when certainly nothing went out."""
    result = {"selected": len(recipients), "sent": 0, "duplicate": 0, "failed": 0, "unknown": 0, "deferred": 0}
    room = max(0, settings.NURTURE_DAILY_BUDGET - await _sent_today(db))
    if kind == WEEKLY:
        share = int(settings.NURTURE_DAILY_BUDGET * WEEKLY_BUDGET_SHARE)
        room = min(room, max(0, share - await _sent_today(db, (WEEKLY,))))
    batch = recipients[: min(settings.NURTURE_MAX_PER_RUN, room)]
    result["deferred"] = len(recipients) - len(batch)
    if result["deferred"]:
        logger.warning(
            "Nurture %s deferred %d of %d (daily budget %d, room %d)",
            kind, result["deferred"], len(recipients), settings.NURTURE_DAILY_BUDGET, room,
        )
    for recipient in batch:
        title, body = copy(recipient)
        if not await _claim(db, recipient, kind, title, body, route):
            result["duplicate"] += 1
            continue
        try:
            delivered = await send(recipient, title, body)
        except Exception:
            logger.exception("Nurture %s send crashed", kind)
            delivered = False
        if delivered:
            result["sent"] += 1
        elif _may_have_arrived(delivered):
            result["unknown"] += 1  # the claim stays: a second mail is worse than none
        else:
            result["failed"] += 1
            await _release(db, recipient, kind)
        await asyncio.sleep(settings.NURTURE_SEND_DELAY_SECONDS)
    return result


def _dry(kind: str, recipients: list[Recipient]) -> dict[str, int | str]:
    logger.info("nurture %s dry run: would send %d (flag off)", kind, len(recipients))
    return {"kind": kind, "mode": "dry_run", "would_send": len(recipients)}


async def run_activation(db: AsyncSession, kind: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    recipients = await select_activation(db, kind, now)
    if not settings.NURTURE_EMAILS_ENABLED:
        return _dry(kind, recipients)

    day = 1 if kind == D1 else 3
    route = settings.NURTURE_START_ROUTE
    push = PushNotificationService()

    def copy(r: Recipient) -> tuple[str, str]:
        return nudge_copy(kind, r.lang)

    async def send(r: Recipient, title: str, body: str) -> bool:
        emailed = await EmailService.send_activation_nudge_email(
            to_email=r.email,
            display_name=r.display_name,
            user_id=r.user_id,
            day=day,
            start_link=_link(route),
            lang=r.lang,
        )
        tokens = await _tokens(db, r.user_id)
        pushed = bool(tokens) and await push.send_nurture(
            tokens=tokens, kind=kind, title=title, body=body, route=route
        )
        return True if pushed else emailed

    return {"kind": kind, "mode": "live", **await _deliver(db, recipients, kind, copy, route, send)}


async def run_streak_risk(db: AsyncSession, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    recipients = await select_streak_risk(db, now)
    if not settings.NURTURE_EMAILS_ENABLED:
        return _dry(STREAK_RISK, recipients)

    route = settings.REMINDER_REVIEW_ROUTE

    def copy(r: Recipient) -> tuple[str, str]:
        return nudge_copy(STREAK_RISK, r.lang, days=r.streak_days)

    async def send(r: Recipient, _title: str, _body: str) -> bool:
        return await EmailService.send_streak_at_risk_email(
            to_email=r.email,
            display_name=r.display_name,
            user_id=r.user_id,
            streak_days=r.streak_days,
            lang=r.lang,
        )

    return {"kind": STREAK_RISK, "mode": "live", **await _deliver(db, recipients, STREAK_RISK, copy, route, send)}


async def run_weekly(db: AsyncSession, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    recipients = await select_weekly(db, now)
    if not settings.NURTURE_EMAILS_ENABLED:
        return _dry(WEEKLY, recipients)

    route = "/"

    def copy(r: Recipient) -> tuple[str, str]:
        return nudge_copy(WEEKLY, r.lang, days=r.streak_days, xp=r.xp)

    async def send(r: Recipient, _title: str, _body: str) -> bool:
        return await EmailService.send_weekly_summary_email(
            to_email=r.email,
            display_name=r.display_name,
            user_id=r.user_id,
            xp=r.xp,
            streak_days=r.streak_days,
            words_learned=r.words,
            lang=r.lang,
        )

    return {"kind": WEEKLY, "mode": "live", **await _deliver(db, recipients, WEEKLY, copy, route, send)}
