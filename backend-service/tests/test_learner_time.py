"""The learner clock: zones, the cutover, zone changes, and the day never going backwards."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
import zoneinfo

import pytest

from app.core import learner_time
from app.core.learner_time import (
    CUTOVER,
    TIMEZONE_CHANGE_COOLDOWN,
    LearnerClock,
    clock_from_columns,
    first_instant_of,
    same_zone,
    set_learner_timezone,
    timezone_fields,
    validate_zone,
)

VN = "Asia/Ho_Chi_Minh"
LA = "America/Los_Angeles"
NY = "America/New_York"
SG = "Asia/Singapore"
KIRITIMATI = "Pacific/Kiritimati"  # UTC+14
GMT_MINUS_12 = "Etc/GMT+12"  # UTC-12, 26 h behind Kiritimati
EXTREMES = [KIRITIMATI, "Pacific/Tongatapu", "Pacific/Chatham", "Asia/Kathmandu", GMT_MINUS_12,
            "Pacific/Pago_Pago", "Pacific/Marquesas", "America/St_Johns", "Australia/Lord_Howe", "UTC"]
TICK = timedelta(microseconds=1)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def cutover_clock(zone: str, now: datetime) -> LearnerClock:
    return clock_from_columns(zone, None, None, now)


@pytest.fixture
def vn_default(monkeypatch):
    monkeypatch.setattr(learner_time.settings, "LEARNER_DEFAULT_TIMEZONE", VN)


# --- zone names ------------------------------------------------------------------------


@pytest.mark.parametrize("name", [VN, "Asia/Saigon", NY, "UTC", KIRITIMATI])
def test_iana_names_are_accepted(name):
    assert validate_zone(name) == name


@pytest.mark.parametrize("name", ["", "../etc/passwd", "localtime", "UTC+7", "A" * 65, None, 7, "Asia/Nowhere"])
def test_anything_else_is_refused(name):
    with pytest.raises(ValueError):
        validate_zone(name)


def test_an_alias_is_the_same_zone_and_a_neighbour_is_not():
    assert same_zone("Asia/Saigon", VN)
    assert same_zone("US/Eastern", NY)
    assert not same_zone("Asia/Bangkok", VN)
    assert not same_zone(None, VN)


def test_zones_do_not_depend_on_the_host_zoneinfo():
    # Ubuntu 24.04 keeps aliases in tzdata-legacy and slim images may have no zoneinfo at all.
    learner_time._zone.cache_clear()
    learner_time._zone_file.cache_clear()
    zoneinfo.reset_tzpath([])
    try:
        assert validate_zone("Asia/Saigon") == "Asia/Saigon"
        assert same_zone("Asia/Saigon", VN) and same_zone("US/Eastern", NY)
        assert first_instant_of(date(2026, 12, 29), "Asia/Saigon") == CUTOVER
        assert "Etc/GMT+12" in learner_time._known_zones() and "localtime" not in learner_time._known_zones()
    finally:
        zoneinfo.reset_tzpath()
        learner_time._zone.cache_clear()
        learner_time._zone_file.cache_clear()


def test_a_bad_stored_zone_falls_back_to_the_default(vn_default):
    clock = clock_from_columns("Not/AZone", None, None, CUTOVER + timedelta(hours=1))
    assert clock.current == VN


# --- the cutover ---------------------------------------------------------------------


def test_the_cutover_is_midnight_in_vietnam():
    assert (CUTOVER.hour, CUTOVER.minute, CUTOVER.utcoffset()) == (17, 0, timedelta(0))
    assert first_instant_of(date(2026, 12, 29), VN) == CUTOVER


def test_a_learner_with_no_zone_has_nothing_pending(vn_default):
    fields = timezone_fields(_user(), CUTOVER - timedelta(days=1))
    assert fields["timezone_pending"] is False
    assert fields["timezone_change_available_at"] is None


def test_no_zone_reads_utc_before_the_cutover_and_vietnam_after(vn_default):
    before = clock_from_columns(None, None, None, CUTOVER - timedelta(minutes=1))
    after = clock_from_columns(None, None, None, CUTOVER)
    assert before.today == date(2026, 12, 28)  # 16:59Z, already 23:59 in Hanoi, still the UTC date
    assert after.today == date(2026, 12, 29)  # 00:00 in Hanoi
    assert (before.zone_now, after.zone_now) == ("UTC", VN)


def test_cutover_days_share_their_edge(vn_default):
    clock = clock_from_columns(None, None, None, CUTOVER + timedelta(hours=2))
    assert clock.bounds(date(2026, 12, 28)) == (at("2026-12-28T00:00"), CUTOVER)
    assert clock.bounds(date(2026, 12, 29)) == (CUTOVER, at("2026-12-29T17:00"))
    assert clock.day_ends_at() == at("2026-12-29T17:00")


def test_as_day_changes_nothing_before_the_switch(vn_default):
    clock = clock_from_columns(None, None, None, at("2026-12-25T10:00"))
    assert clock.as_day(date(2026, 12, 24)) == date(2026, 12, 24)
    assert clock.today == date(2026, 12, 25)


# --- worked cases from the design ---------------------------------------------------


def test_case1_dawn_learner_keeps_one_step_a_day_across_the_cutover():
    # Studies 06:30 Hanoi every day = 23:30Z the day before. The last session before the
    # cutover (23:30Z Dec 27, 06:30 Dec 28 Hanoi) was stored as the UTC date Dec 27.
    clock = cutover_clock(VN, at("2026-12-28T23:30"))  # 06:30 Dec 29 Hanoi
    assert clock.today == date(2026, 12, 29)
    assert clock.as_day(date(2026, 12, 27)) == date(2026, 12, 28)
    assert clock.streak_days(10, date(2026, 12, 27)) == 10  # alive: yesterday, then +1 today


def test_case2_two_sessions_either_side_of_the_cutover_are_two_days():
    morning = cutover_clock(VN, at("2026-12-28T10:00"))
    evening = cutover_clock(VN, at("2026-12-28T17:30"))
    assert morning.today == date(2026, 12, 28)
    assert evening.today == date(2026, 12, 29)
    assert evening.as_day(morning.today) == date(2026, 12, 28)  # yesterday: +1, reward claimable again


def test_case3_an_evening_session_bridges_seven_hours_of_grace():
    clock = cutover_clock(VN, at("2026-12-29T23:30"))  # 06:30 Dec 30 Hanoi
    # Last session 10:00Z Dec 27 (17:00 Hanoi Dec 27), stored Dec 27, read as Dec 28: not broken.
    assert clock.as_day(date(2026, 12, 27)) == date(2026, 12, 28)
    assert clock.today == date(2026, 12, 30)
    assert clock.streak_days(5, date(2026, 12, 27)) == 0  # two local days: still a missed day


def test_case4_quests_of_the_first_local_day_start_at_the_cutover():
    clock = cutover_clock(VN, at("2026-12-29T01:00"))
    start, end = clock.bounds(clock.today)
    assert (start, end) == (CUTOVER, at("2026-12-29T17:00"))
    # Nothing done on the UTC day before (which ends at the cutover) falls in this window.
    assert clock.bounds(date(2026, 12, 28))[1] == start


def test_case5_west_of_utc_withholds_one_step_and_never_breaks():
    # 03:00Z Dec 28 = 22:00 Dec 27 in New York, stored as the UTC date Dec 28.
    evening = cutover_clock(NY, at("2026-12-29T03:00"))  # 22:00 Dec 28 New York
    assert evening.today == date(2026, 12, 28)
    assert evening.as_day(date(2026, 12, 28)) == date(2026, 12, 28)  # already counted today
    next_day = cutover_clock(NY, at("2026-12-29T15:00"))
    assert next_day.today == date(2026, 12, 29)
    assert next_day.streak_days(3, date(2026, 12, 28)) == 3


def test_case6_singapore_withholds_one_step():
    clock = cutover_clock(SG, at("2026-12-29T02:00"))  # 10:00 Dec 29 Singapore
    # 16:30Z Dec 28 was already 00:30 Dec 29 in Singapore.
    assert clock.as_day(date(2026, 12, 28)) == date(2026, 12, 29) == clock.today


def test_plus_fourteen_reads_the_cutover_day_as_tomorrow():
    clock = cutover_clock(KIRITIMATI, at("2026-12-28T18:00"))  # 08:00 Dec 29 local
    assert clock.today == date(2026, 12, 29)
    assert clock.bounds(date(2026, 12, 29))[0] == CUTOVER
    assert clock.as_day(date(2026, 12, 28)) == date(2026, 12, 29)
    later = cutover_clock(KIRITIMATI, at("2026-12-29T11:00"))  # 01:00 Dec 30 local
    assert later.today == date(2026, 12, 30)
    assert later.streak_days(4, date(2026, 12, 28)) == 4


def test_case7_new_york_days_follow_dst():
    clock = LearnerClock(previous=NY, current=NY, switch_at=at("2020-01-01T00:00"), now=at("2027-06-01T12:00"))
    spring = clock.bounds(date(2027, 3, 14))
    autumn = clock.bounds(date(2027, 11, 7))
    assert spring[1] - spring[0] == timedelta(hours=23)
    assert autumn[1] - autumn[0] == timedelta(hours=25)
    assert spring[0] == at("2027-03-14T05:00")
    assert clock.day_of(spring[1] - TICK) == date(2027, 3, 14)


def test_case8_a_later_move_uses_the_same_rule():
    # New York since long ago; moved to Hanoi at 01:00Z Mar 3 (20:00 Mar 2 NY, 08:00 Mar 3 Hanoi).
    switch = at("2027-03-03T01:00")
    clock = LearnerClock(previous=NY, current=VN, switch_at=switch, now=at("2027-03-03T02:00"))
    assert clock.today == date(2027, 3, 3)
    assert clock.as_day(date(2027, 3, 2)) == date(2027, 3, 3)  # Mar 2 in NY ended inside Mar 3 Hanoi
    assert clock.bounds(date(2027, 3, 2)) == (at("2027-03-02T05:00"), switch)
    assert clock.bounds(date(2027, 3, 3)) == (switch, at("2027-03-03T17:00"))


# --- properties ------------------------------------------------------------------------


def _assert_contiguous(clock: LearnerClock, first: date, last: date, *, step: int = 1) -> None:
    day = first
    while day <= last:
        start, end = clock.bounds(day)
        assert start <= end, (clock, day)
        assert end == clock.bounds(day + timedelta(days=1))[0], (clock, day)
        if start < end:
            assert clock.day_of(start) == day, (clock, day)
            assert clock.day_of(end - TICK) == day, (clock, day)
        day += timedelta(days=step)


def test_every_zone_has_contiguous_days_through_the_cutover_and_dst_2026_2028():
    for zone in sorted(learner_time._known_zones()):
        clock = LearnerClock(previous="UTC", current=zone, switch_at=CUTOVER, now=CUTOVER)
        _assert_contiguous(clock, date(2026, 1, 1), date(2028, 12, 31), step=3)
        _assert_contiguous(clock, date(2026, 12, 20), date(2027, 1, 5))
        assert clock.day_of(CUTOVER) >= clock.day_of(CUTOVER - TICK), zone


def test_first_instant_matches_the_zone_calendar_in_every_zone():
    for zone in sorted(learner_time._known_zones()):
        for day in (date(2026, 3, 8), date(2026, 3, 29), date(2027, 10, 31), date(2027, 11, 7), date(2028, 9, 3)):
            first = first_instant_of(day, zone)
            assert learner_time.date_in(zone, first) == day, (zone, day)
            assert learner_time.date_in(zone, first - TICK) < day, (zone, day)


def _user(zone=None, previous=None, effective_at=None):
    return SimpleNamespace(
        id="u", timezone=zone, previous_timezone=previous, timezone_effective_at=effective_at
    )


class _Db:
    """Enough of a session for set_learner_timezone: no reminder row, audit rows collected."""

    def __init__(self):
        self.added = []

    async def execute(self, *_args, **_kwargs):
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        return result

    def add(self, row):
        self.added.append(row)


def _assert_never_backwards(after, now, day_before):
    assert after.today >= day_before
    # Every instant on either side of the switch, and around it, reads a non-decreasing day.
    probes = [now, after.switch_at - TICK, after.switch_at, after.switch_at + TICK]
    probes += [now + timedelta(hours=h) for h in range(0, 60)]
    days = [after.day_of(t) for t in sorted(t for t in probes if t >= now)]
    assert days == sorted(days), (after, now)


async def test_moving_25_hours_west_is_refused_rather_than_living_a_day_twice():
    # 11:00Z: 01:00 tomorrow on Kiritimati, 23:00 yesterday at UTC-12. Every UTC-12 midnight
    # is already the next day on Kiritimati, so no switch keeps the day from going back.
    for far_west in (GMT_MINUS_12, "Pacific/Pago_Pago"):
        user = _user(KIRITIMATI, previous="UTC", effective_at=at("2026-01-01T00:00"))
        now = at("2027-02-10T11:00")
        db = _Db()
        change = await set_learner_timezone(db, user, far_west, now)
        assert change.status == "unsupported"
        assert (user.timezone, user.timezone_effective_at) == (KIRITIMATI, at("2026-01-01T00:00"))
        assert db.added == []


async def test_moving_24_hours_west_waits_until_the_day_in_force_has_begun():
    # Tongatapu (+13) to Honolulu (-10) is 23 h; Kiritimati (+14) to Honolulu is 24 h.
    for east in ("Pacific/Tongatapu", KIRITIMATI):
        user = _user(east, previous="UTC", effective_at=at("2026-01-01T00:00"))
        now = at("2027-02-10T11:00")
        day_before = learner_time.learner_clock(user, now).today
        change = await set_learner_timezone(_Db(), user, "Pacific/Honolulu", now)
        assert change.status == "pending"
        after = learner_time.learner_clock(user, now)
        assert after.day_of(after.switch_at - TICK) <= after.day_of(after.switch_at)
        _assert_never_backwards(after, now, day_before)


async def test_random_zone_changes_never_move_the_day_backwards():
    rng = random.Random(42)
    zones = sorted(learner_time._known_zones())
    refused = 0
    for i in range(2000):
        # A quarter of the draws pair the extremes of the offset range (+14 / -12, odd offsets).
        pick = (lambda: rng.choice(EXTREMES)) if i % 4 == 0 else (lambda: rng.choice(zones))
        user = _user(pick(), effective_at=at("2026-01-01T00:00"), previous="UTC")
        now = at("2027-01-01T00:00") + timedelta(minutes=rng.randrange(0, 60 * 24 * 365))
        before = learner_time.learner_clock(user, now)
        day_before = before.today
        change = await set_learner_timezone(_Db(), user, pick(), now, bypass_cooldown=True)
        after = learner_time.learner_clock(user, now)
        _assert_never_backwards(after, now, day_before)
        refused += change.status == "unsupported"
        # A last-day pointer written before the change is never read as later than today.
        assert after.as_day(day_before) <= max(after.today, day_before)
    assert 0 < refused < 100  # only the pairs more than 24 h apart


# --- zone changes ----------------------------------------------------------------------


async def test_moving_east_takes_effect_at_once():
    user = _user(LA, previous="UTC", effective_at=at("2026-01-01T00:00"))
    now = at("2027-02-01T20:00")  # 12:00 LA, 03:00 Feb 2 Hanoi
    change = await set_learner_timezone(_Db(), user, VN, now)
    assert change.status == "applied"
    assert (user.timezone, user.previous_timezone, user.timezone_effective_at) == (VN, LA, now)
    assert learner_time.learner_clock(user, now).today == date(2027, 2, 2)


async def test_moving_west_waits_for_the_new_zones_midnight():
    user = _user(VN, previous="UTC", effective_at=at("2026-01-01T00:00"))
    now = at("2027-02-01T23:00")  # 06:00 Feb 2 Hanoi, 15:00 Feb 1 LA
    db = _Db()
    change = await set_learner_timezone(db, user, LA, now)
    assert change.status == "pending"
    assert user.timezone_effective_at == at("2027-02-02T08:00")  # 00:00 Feb 2 LA
    clock = learner_time.learner_clock(user, now)
    assert clock.today == date(2027, 2, 2)  # still Hanoi's Feb 2
    assert clock.bounds(date(2027, 2, 2)) == (at("2027-02-01T17:00"), at("2027-02-03T08:00"))
    assert [row.action for row in db.added] == ["timezone_change"]


async def test_a_missed_day_is_not_bought_back_by_moving_west():
    # Last active Feb 1 (Hanoi), missed Feb 2, at 06:00 Feb 3 Hanoi switches to LA (still Feb 2 there).
    user = _user(VN, previous="UTC", effective_at=at("2026-01-01T00:00"))
    now = at("2027-02-02T23:00")
    await set_learner_timezone(_Db(), user, LA, now)
    clock = learner_time.learner_clock(user, now)
    assert clock.today == date(2027, 2, 3)
    assert clock.streak_days(9, date(2027, 2, 1)) == 0


async def test_a_second_change_within_72_hours_is_ignored():
    user = _user(VN, previous="UTC", effective_at=at("2027-02-01T00:00"))
    now = at("2027-02-02T12:00")
    change = await set_learner_timezone(_Db(), user, LA, now)
    assert change.status == "cooldown"
    assert change.available_at == at("2027-02-01T00:00") + TIMEZONE_CHANGE_COOLDOWN
    assert user.timezone == VN


async def test_a_pending_change_is_replaced_from_the_same_previous_zone():
    user = _user(VN, previous="UTC", effective_at=at("2026-01-01T00:00"))
    now = at("2027-02-01T23:00")
    await set_learner_timezone(_Db(), user, LA, now)
    assert user.timezone_effective_at > now
    later = now + timedelta(hours=1)
    change = await set_learner_timezone(_Db(), user, NY, later)
    assert user.previous_timezone == VN
    assert user.timezone == NY
    assert change.status == "pending"
    assert user.timezone_effective_at == at("2027-02-02T05:00")  # 00:00 Feb 2 NY


async def test_an_alias_of_the_configured_zone_is_no_change():
    user = _user(VN, previous="UTC", effective_at=at("2026-01-01T00:00"))
    change = await set_learner_timezone(_Db(), user, "Asia/Saigon", at("2027-02-01T00:00"))
    assert change.status == "unchanged"
    assert user.timezone == VN


async def test_the_configured_zone_is_unchanged_and_keeps_the_cutover(vn_default):
    user = _user()
    change = await set_learner_timezone(_Db(), user, VN, CUTOVER - timedelta(days=2))
    assert change.status == "unchanged"
    assert user.timezone is None and user.timezone_effective_at is None
