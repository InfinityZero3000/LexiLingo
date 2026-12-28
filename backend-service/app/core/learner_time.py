"""The learner's day: the one clock for streak, daily quests, daily reward and DailyActivity.

A learner's day is a calendar date in their own time zone (`users.timezone`, default
`settings.LEARNER_DEFAULT_TIMEZONE`). Time zones change, so a clock holds two zones and
the instant the second took over: before `switch_at` the day is read in `previous`, from
then on in `current`. Every change is placed so the day never goes backwards (no date is
lived twice), which is what keeps a streak or a daily reward from being earned twice.

Rows written before a learner's zone took over are read as zone changes too: a learner
with no `timezone_effective_at` was on UTC until CUTOVER. The weekly league is not a
learner day: it stays on UTC weeks (`app/core/weeks.py`).

Compute the clock once per request or award and pass `day` down.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from importlib.resources import files
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = logging.getLogger(__name__)

# Midnight in Asia/Ho_Chi_Minh: everyone without a zone of their own leaves UTC days here.
# Must be after the release that ships this module; move it to the next 17:00Z if it slips.
# After it, never roll back to an image without this module: the old code reads a "last
# active" date later than its UTC today as a broken streak.
CUTOVER = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
TIMEZONE_CHANGE_COOLDOWN = timedelta(hours=72)
MAX_ZONE_NAME = 64
_TICK = timedelta(microseconds=1)


def utcnow() -> datetime:
    """The instant every learner clock reads by default (tests move it)."""
    return datetime.now(UTC)


# Zones come from the pip `tzdata` package (requirements.txt), never the host's zoneinfo:
# Ubuntu 24.04 moved aliases such as Asia/Saigon to tzdata-legacy and slim images may have
# none, so the host would decide which names exist and what their rules are.
@lru_cache(maxsize=1)
def _known_zones() -> frozenset[str]:
    try:
        return frozenset(files("tzdata").joinpath("zones").read_text().split())
    except (ImportError, OSError):
        return frozenset(available_timezones())


def validate_zone(name: object) -> str:
    """The IANA name if it is one this server knows, else ValueError (no paths, no offsets)."""
    if not isinstance(name, str) or not name or len(name) > MAX_ZONE_NAME:
        raise ValueError("timezone must be an IANA name such as Asia/Ho_Chi_Minh")
    if name not in _known_zones() or name == "localtime":
        raise ValueError("timezone must be an IANA name such as Asia/Ho_Chi_Minh")
    try:
        _zone(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("timezone must be an IANA name such as Asia/Ho_Chi_Minh") from exc
    return name


@lru_cache(maxsize=512)
def _zone_file(name: str) -> bytes | None:
    """The compiled tz rules of `name` in tzdata; a link (Asia/Saigon) has its target's bytes."""
    try:
        return files("tzdata.zoneinfo").joinpath(*name.split("/")).read_bytes()
    except (ImportError, OSError, ValueError):
        return None


@lru_cache(maxsize=512)
def _zone(name: str) -> ZoneInfo:
    rules = _zone_file(name)
    if rules is None:
        return ZoneInfo(name)
    from io import BytesIO

    return ZoneInfo.from_file(BytesIO(rules), key=name)


def same_zone(first: str | None, second: str | None) -> bool:
    """Whether two names are one zone (an alias such as Asia/Saigon is not a change)."""
    if first is None or second is None:
        return first == second
    if first == second:
        return True
    rules = _zone_file(first)
    return rules is not None and rules == _zone_file(second)


def _safe_zone_name(name: str | None, fallback: str) -> str:
    try:
        return validate_zone(name)
    except ValueError:
        return fallback


def default_zone_name() -> str:
    return _safe_zone_name(settings.LEARNER_DEFAULT_TIMEZONE, "UTC")


def _aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def date_in(zone: str, moment: datetime) -> date:
    return _aware(moment).astimezone(_zone(zone)).date()


def first_instant_of(day: date, zone: str) -> datetime:
    """The first UTC instant of `day` in `zone` (a midnight skipped by DST maps to the jump)."""
    return datetime.combine(day, time.min, tzinfo=_zone(zone)).replace(fold=0).astimezone(UTC)


def next_local_time(time_text: str, zone: str, now: datetime) -> datetime:
    """The next UTC instant the clock in `zone` reads HH:MM (strictly after `now`)."""
    hour, minute = (int(part) for part in time_text.split(":"))
    local_now = _aware(now).astimezone(_zone(zone))
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(UTC)


@dataclass(frozen=True)
class LearnerClock:
    previous: str
    current: str
    switch_at: datetime
    now: datetime

    def zone_at(self, moment: datetime) -> str:
        return self.previous if _aware(moment) < self.switch_at else self.current

    def day_of(self, moment: datetime) -> date:
        return date_in(self.zone_at(moment), moment)

    @property
    def today(self) -> date:
        return self.day_of(self.now)

    @property
    def zone_now(self) -> str:
        return self.zone_at(self.now)

    @property
    def local_now(self) -> datetime:
        return self.now.astimezone(_zone(self.zone_now))

    def _first(self, day: date) -> datetime:
        in_previous = first_instant_of(day, self.previous)
        if in_previous < self.switch_at:
            return in_previous
        return max(self.switch_at, first_instant_of(day, self.current))

    def bounds(self, day: date) -> tuple[datetime, datetime]:
        """[start, end) of a learner day in UTC; consecutive days share their edge."""
        return self._first(day), self._first(day + timedelta(days=1))

    def day_ends_at(self) -> datetime:
        return self.bounds(self.today)[1]

    def streak_days(self, current_streak: int | None, last_activity_date: date | None) -> int:
        """The streak as it stands today (0 once a day was missed); stored counters stay untouched."""
        from app.services.streak_state import effective_streak_days

        return effective_streak_days(current_streak, self.as_day(last_activity_date), today=self.today)

    def as_day(self, stored: date | None) -> date | None:
        """A stored "last day" pointer read on this clock's calendar.

        A date written under the previous zone may stand for a later local day in the
        current one (VN learner at 06:30 local, written as yesterday's UTC date). It is read
        as the latest current-zone day any instant of that previous-zone day (before the
        switch) falls on. That is never earlier than the stored date, so no streak breaks,
        and never later than the current-zone date at the switch, so a day cannot be
        credited twice. Before the switch the stored date is returned unchanged.
        """
        if stored is None or self.now < self.switch_at:
            return stored
        first_new = date_in(self.current, self.switch_at)
        if stored >= first_new:
            return stored
        latest = min(first_instant_of(stored + timedelta(days=1), self.previous), self.switch_at) - _TICK
        return max(stored, date_in(self.current, latest))


def clock_from_columns(
    zone: str | None,
    previous: str | None,
    effective_at: datetime | None,
    now: datetime | None = None,
) -> LearnerClock:
    now = _aware(now) if now is not None else utcnow()
    # Anything that is not a real column value (a test double, a stray row) reads as unset.
    zone = zone if isinstance(zone, str) else None
    previous = previous if isinstance(previous, str) else None
    effective_at = effective_at if isinstance(effective_at, datetime) else None
    current = _safe_zone_name(zone, default_zone_name()) if zone else default_zone_name()
    if effective_at is None:
        return LearnerClock(previous="UTC", current=current, switch_at=CUTOVER, now=now)
    return LearnerClock(
        previous=_safe_zone_name(previous, "UTC") if previous else "UTC",
        current=current,
        switch_at=_aware(effective_at),
        now=now,
    )


def _column(user: object, name: str, kind: type) -> object:
    value = getattr(user, name, None)
    return value if isinstance(value, kind) else None


def learner_clock(user: object, now: datetime | None = None) -> LearnerClock:
    return clock_from_columns(
        getattr(user, "timezone", None),
        getattr(user, "previous_timezone", None),
        getattr(user, "timezone_effective_at", None),
        now,
    )


async def load_learner_clock(
    db: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> LearnerClock:
    from app.models.user import User

    row = (
        await db.execute(
            select(User.timezone, User.previous_timezone, User.timezone_effective_at).where(
                User.id == user_id
            )
        )
    ).first()
    if row is None:
        return clock_from_columns(None, None, None, now)
    return clock_from_columns(row[0], row[1], row[2], now)


def change_available_at(clock: LearnerClock, effective_at: datetime | None) -> datetime | None:
    """When the next zone change will be accepted, or None if it would be now."""
    if effective_at is None or clock.now < clock.switch_at:
        return None
    available = clock.switch_at + TIMEZONE_CHANGE_COOLDOWN
    return available if clock.now < available else None


def timezone_fields(user: object, now: datetime | None = None) -> dict:
    """The zone fields of a user response: what the app compares with the device zone."""
    clock = learner_clock(user, now)
    effective_at = _column(user, "timezone_effective_at", datetime)
    return {
        "timezone": clock.current,
        # A learner with no zone of their own has not asked for anything: the cutover is not theirs.
        "timezone_pending": effective_at is not None and clock.now < clock.switch_at,
        "timezone_effective_at": clock.switch_at,
        "timezone_change_available_at": change_available_at(clock, effective_at),
    }


def _west_switch(in_force: str, new: str, target: date) -> datetime | None:
    """The first new-zone midnight at which the day does not go backwards, if there is one.

    Switching at the start of day Y in the new zone is safe when the zone in force has not
    yet passed Y just before it. Zones up to 24 h apart always have such a midnight (found
    within a step or two around DST); more than 24 h apart (+14 to -11 or -12) never do:
    every new-zone midnight is already the next day in the zone in force.
    """
    for _ in range(3):
        effective = first_instant_of(target, new)
        if date_in(in_force, effective - _TICK) <= target:
            return effective
        target += timedelta(days=1)
    return None


@dataclass(frozen=True)
class TimezoneChange:
    status: str  # unchanged | applied | pending | cooldown | unsupported (> 24 h west)
    effective_at: datetime | None
    available_at: datetime | None


async def set_learner_timezone(
    db: AsyncSession,
    user: object,
    new: str,
    now: datetime | None = None,
    *,
    bypass_cooldown: bool = False,
    request: object | None = None,
) -> TimezoneChange:
    """Change the learner's zone so that their day never goes backwards. Never commits.

    East (the new zone's date is not behind): effective now, today ends early. West: effective
    at a midnight of the new zone no earlier than today in force, so today runs long. A move
    more than 24 h west has no such midnight and is refused (`unsupported`). A change still pending is
    replaced, measured from the same previous zone. Within 72 h of the last change nothing
    changes (`cooldown`): flipping zones must not buy a day.
    """
    new = validate_zone(new)
    now = _aware(now) if now is not None else utcnow()
    clock = learner_clock(user, now)
    effective_before = _column(user, "timezone_effective_at", datetime)
    configured = _column(user, "timezone", str) or default_zone_name()
    if same_zone(new, configured):
        await _mirror_reminder_zone(db, user.id, new, now)
        return TimezoneChange("unchanged", clock.switch_at, change_available_at(clock, effective_before))
    available = None if bypass_cooldown else change_available_at(clock, effective_before)
    if available is not None:
        return TimezoneChange("cooldown", clock.switch_at, available)

    in_force = clock.zone_now
    new_day, day_now = date_in(new, now), date_in(in_force, now)
    if new_day >= day_now:
        effective = now
    else:
        effective = _west_switch(in_force, new, max(new_day + timedelta(days=1), day_now))
        if effective is None:
            return TimezoneChange("unsupported", clock.switch_at, None)

    user.previous_timezone = in_force
    user.timezone = new
    user.timezone_effective_at = effective
    await _mirror_reminder_zone(db, user.id, new, now)

    from app.services.admin_audit import build_audit_log

    db.add(
        build_audit_log(
            actor_id=user.id,
            action="timezone_change",
            resource_type="user",
            resource_id=str(user.id),
            details=json.dumps(
                {
                    "from": in_force,
                    "to": new,
                    "effective_at": effective.isoformat(),
                    "bypass_cooldown": bypass_cooldown,
                }
            ),
            request=request,
        )
    )
    return TimezoneChange("applied" if effective <= now else "pending", effective, None)


def log_cutover() -> None:
    """Startup note of the cutover, so a log shows which side of it a process booted on."""
    now = utcnow()
    logger.info(
        "learner day: CUTOVER %s (%s), default zone %s",
        CUTOVER.isoformat(),
        "passed" if now >= CUTOVER else "ahead",
        default_zone_name(),
    )


async def _mirror_reminder_zone(db: AsyncSession, user_id: uuid.UUID, zone: str, now: datetime) -> None:
    """Reminder times are local times; they follow the learner's zone at once."""
    from app.models.reminder import UserReminderPreference

    preference = (
        await db.execute(select(UserReminderPreference).where(UserReminderPreference.user_id == user_id))
    ).scalar_one_or_none()
    if preference is None or preference.timezone == zone:
        return
    await db.execute(
        update(UserReminderPreference)
        .where(UserReminderPreference.user_id == user_id)
        .values(
            timezone=zone,
            next_check_at=next_local_time(preference.reminder_time_local, zone, now),
            updated_at=now,
        )
    )
