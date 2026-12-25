"""The learner's day end to end: streak, quests, daily reward, league week, zone changes."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core import learner_time
from app.core.learner_time import CUTOVER
from app.models.gamification import ChallengeRewardClaim, LeaderboardEntry
from app.models.games import XPTransaction
from app.models.progress import DailyActivity, LessonCompletion, Streak
from app.models.proficiency import SkillDailyStat, SkillType
from app.models.rbac import AuditLog
from app.models.reminder import UserReminderPreference
from app.routes import challenges
from app.schemas.proficiency import ExerciseResult
from app.services import streak_service
from app.services.exercise_evidence import roll_up_daily_stats
from app.services.reward_reconciliation import reconcile_rewards
from app.services.xp_service import award_xp_transaction

VN = "Asia/Ho_Chi_Minh"
NY = "America/New_York"
LA = "America/Los_Angeles"
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.fixture
def clock(monkeypatch):
    """Move every learner clock (and the awards that read it) to a chosen instant."""
    state = {"now": at("2026-12-25T12:00")}
    monkeypatch.setattr(learner_time, "utcnow", lambda: state["now"])
    monkeypatch.setattr(streak_service, "check_achievements_for_user", AsyncMock(return_value=[]))

    def move(text: str) -> datetime:
        state["now"] = at(text)
        return state["now"]

    return move


@pytest.fixture
def vn_default(monkeypatch):
    monkeypatch.setattr(learner_time.settings, "LEARNER_DEFAULT_TIMEZONE", VN)


async def _zone(db, user, zone: str, since: datetime = LONG_AGO, previous: str = "UTC") -> None:
    user.timezone, user.previous_timezone, user.timezone_effective_at = zone, previous, since
    await db.commit()


async def _award(db, user, key: str, xp: int = 10, source: str = "podcast"):
    return await award_xp_transaction(db=db, user=user, source=source, base_xp=xp, source_id=key)


async def _streak(db, user) -> Streak:
    return (
        await db.execute(
            select(Streak).where(Streak.user_id == user.id).execution_options(populate_existing=True)
        )
    ).scalar_one()


# --- AC3: streak across the cutover --------------------------------------------------


async def test_dawn_learner_gains_one_day_each_morning_across_the_cutover(
    db_session, test_user, clock, vn_default
):
    # 06:30 in Hanoi every morning is 23:30Z the evening before; the cutover is 17:00Z Dec 28.
    for i in range(10):
        clock((datetime(2026, 12, 23, 23, 30) + timedelta(days=i)).isoformat())
        await _award(db_session, test_user, f"dawn:{i}")
    streak = await _streak(db_session, test_user)
    assert (streak.current_streak, streak.total_days_active) == (10, 10)
    days = sorted(
        (await db_session.scalars(select(DailyActivity.activity_date).where(DailyActivity.user_id == test_user.id))).all()
    )
    # UTC dates until the cutover, Hanoi dates after it; Dec 28 is the short transition day.
    assert days[:5] == [date(2026, 12, d) for d in range(23, 28)]
    assert days[5:] == [date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2)]


async def test_the_cutover_never_breaks_a_streak_and_never_counts_a_day_twice(
    db_session, test_user, clock, vn_default
):
    clock("2026-12-28T10:00")  # 17:00 Dec 28 Hanoi, still a UTC day
    await _award(db_session, test_user, "a")
    clock("2026-12-28T16:30")  # same UTC day
    await _award(db_session, test_user, "b")
    assert (await _streak(db_session, test_user)).current_streak == 1
    clock("2026-12-28T17:30")  # 00:30 Dec 29 Hanoi: a new learner day
    await _award(db_session, test_user, "c")
    assert (await _streak(db_session, test_user)).current_streak == 2


# --- AC3: quests ---------------------------------------------------------------------

QUEST = {
    "id": "earn_xp", "title": "XP Hunter", "description": "Earn 1 XP", "icon": "*",
    "category": "xp", "target": 1, "xp_reward": 10,
}


@pytest.fixture
def one_quest(monkeypatch):
    monkeypatch.setattr(challenges, "get_challenges_for_user", lambda *_: [dict(QUEST)])
    monkeypatch.setattr(challenges, "calculate_challenge_progress", AsyncMock(return_value=99))


async def _claim(client, headers):
    return await client.post("/api/v1/challenges/daily/earn_xp/claim", headers=headers)


async def test_a_quest_pays_once_per_local_day(async_client, auth_headers, db_session, test_user, clock, one_quest):
    await _zone(db_session, test_user, VN)
    clock("2026-12-30T23:30")  # 06:30 Dec 31 Hanoi, still Dec 30 in UTC
    assert (await _claim(async_client, auth_headers)).status_code == 200
    clock("2026-12-31T01:00")  # 08:00 Dec 31 Hanoi: a new UTC date, the same learner day
    second = await _claim(async_client, auth_headers)
    assert second.status_code == 400, second.text
    clock("2026-12-31T17:30")  # 00:30 Jan 1 Hanoi
    assert (await _claim(async_client, auth_headers)).status_code == 200
    keys = sorted(
        (await db_session.scalars(select(XPTransaction.source_id).where(XPTransaction.source == "daily_challenge"))).all()
    )
    assert keys == ["daily:earn_xp:2026-12-31", "daily:earn_xp:2027-01-01"]
    claims = (await db_session.scalars(select(ChallengeRewardClaim.claim_date))).all()
    assert sorted(claims) == [at("2026-12-30T17:00"), at("2026-12-31T17:00")]


async def test_quests_reset_at_the_cutover(async_client, auth_headers, db_session, test_user, clock, one_quest, vn_default):
    clock("2026-12-28T10:00")
    assert (await _claim(async_client, auth_headers)).status_code == 200
    clock("2026-12-28T16:30")
    assert (await _claim(async_client, auth_headers)).status_code == 400
    clock("2026-12-28T17:30")
    assert (await _claim(async_client, auth_headers)).status_code == 200


async def test_daily_quests_report_the_learner_day_and_an_aware_expiry(
    async_client, auth_headers, db_session, test_user, clock, monkeypatch
):
    monkeypatch.setattr(challenges, "get_challenges_for_user", lambda *_: [dict(QUEST)])
    await _zone(db_session, test_user, VN)
    clock("2026-12-31T01:00")
    response = await async_client.get("/api/v1/challenges/daily", headers=auth_headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["day"], data["day_ends_at"]) == ("2026-12-31", "2026-12-31T17:00:00+00:00")
    assert data["challenges"][0]["expires_at"] == "2026-12-31T17:00:00+00:00"


async def test_quest_progress_counts_inside_the_learner_day(db_session, test_user, test_lesson, clock):
    await _zone(db_session, test_user, VN)
    clock("2026-12-31T01:00")
    db_session.add_all([
        # 01:00 Dec 31 Hanoi (still Dec 30 in UTC): counts.
        LessonCompletion(user_id=test_user.id, lesson_id=test_lesson.id, is_passed=True, best_score=100,
                         completed_at=at("2026-12-30T18:00")),
    ])
    await db_session.commit()
    quest = {"id": "complete_lessons", "category": "lesson", "target": 1}
    clock_now = learner_time.learner_clock(test_user)
    assert await challenges.calculate_challenge_progress(db_session, test_user.id, quest, clock_now.today) == 1
    assert await challenges.calculate_challenge_progress(
        db_session, test_user.id, quest, clock_now.today - timedelta(days=1)
    ) == 0


async def test_grammar_drill_reads_the_skill_stats_of_the_learner_day(db_session, test_user, clock):
    await _zone(db_session, test_user, VN)
    clock("2026-12-30T18:00")  # 01:00 Dec 31 Hanoi
    result = ExerciseResult(
        exercise_type="grammar", skill="grammar", difficulty_level="A1", is_correct=True, score=100,
    )
    await roll_up_daily_stats(db_session, test_user.id, [result])
    await db_session.commit()
    days = (await db_session.scalars(select(SkillDailyStat.day).where(SkillDailyStat.skill == SkillType.GRAMMAR))).all()
    assert days == [date(2026, 12, 31)]
    quest = {"id": "grammar_drill", "category": "lesson", "target": 1}
    assert await challenges.calculate_challenge_progress(db_session, test_user.id, quest, date(2026, 12, 31)) == 1


# --- AC3: daily reward -----------------------------------------------------------------


async def test_the_daily_reward_is_one_per_local_day(async_client, auth_headers, db_session, test_user, clock):
    await _zone(db_session, test_user, VN)
    clock("2026-12-30T23:30")  # 06:30 Dec 31 Hanoi
    await _award(db_session, test_user, "morning")
    url = "/api/v1/progress/streak/claim-daily-reward"
    assert (await async_client.post(url, headers=auth_headers)).status_code == 200
    clock("2026-12-31T01:00")  # a new UTC date, the same learner day
    assert (await async_client.post(url, headers=auth_headers)).status_code == 400
    clock("2026-12-31T17:30")  # Jan 1 in Hanoi: nothing done yet today
    assert (await async_client.post(url, headers=auth_headers)).status_code == 400
    await _award(db_session, test_user, "next")
    assert (await async_client.post(url, headers=auth_headers)).status_code == 200


async def test_streak_responses_carry_the_learner_day(async_client, auth_headers, db_session, test_user, clock):
    await _zone(db_session, test_user, VN)
    clock("2026-12-31T01:00")
    data = (await async_client.get("/api/v1/progress/streak", headers=auth_headers)).json()["data"]
    assert (data["day"], data["day_ends_at"]) == ("2026-12-31", "2026-12-31T17:00:00+00:00")


# --- AC3: the league stays on UTC weeks -----------------------------------------------


async def test_new_york_sunday_night_is_sunday_for_the_day_and_monday_for_the_league(
    db_session, test_user, clock
):
    await _zone(db_session, test_user, NY)
    clock("2027-01-04T04:00")  # 23:00 Sun Jan 3 in New York
    await _award(db_session, test_user, "late")
    daily = (await db_session.scalars(select(DailyActivity).where(DailyActivity.user_id == test_user.id))).one()
    entry = (await db_session.scalars(select(LeaderboardEntry).where(LeaderboardEntry.user_id == test_user.id))).one()
    ledger = (await db_session.scalars(select(XPTransaction).where(XPTransaction.user_id == test_user.id))).one()
    assert daily.activity_date == ledger.learner_day == date(2027, 1, 3)
    assert entry.week_start == at("2027-01-04T00:00")


async def test_hanoi_monday_morning_still_counts_for_last_weeks_league(db_session, test_user, clock):
    await _zone(db_session, test_user, VN)
    clock("2027-01-03T18:00")  # 01:00 Mon Jan 4 in Hanoi, still Sunday in UTC
    await _award(db_session, test_user, "early")
    daily = (await db_session.scalars(select(DailyActivity).where(DailyActivity.user_id == test_user.id))).one()
    entry = (await db_session.scalars(select(LeaderboardEntry).where(LeaderboardEntry.user_id == test_user.id))).one()
    assert daily.activity_date == date(2027, 1, 4)
    assert entry.week_start == at("2026-12-28T00:00")


# --- AC3: zone changes -------------------------------------------------------------------


async def test_put_me_validates_the_zone_and_audits_the_change(async_client, auth_headers, db_session, test_user, clock):
    clock("2027-02-01T15:00")
    bad = await async_client.put("/api/v1/users/me", json={"timezone": "../etc/passwd"}, headers=auth_headers)
    assert bad.status_code == 422
    ok = await async_client.put("/api/v1/users/me", json={"timezone": NY}, headers=auth_headers)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert (body["timezone"], body["timezone_pending"]) == (NY, False)
    db_session.expire_all()
    await db_session.refresh(test_user)
    assert (test_user.timezone, test_user.previous_timezone) == (NY, "UTC")
    audit = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "timezone_change"))).all()
    assert len(audit) == 1 and NY in audit[0].details


async def test_flipping_zones_inside_72_hours_changes_nothing(async_client, auth_headers, db_session, test_user, clock):
    clock("2027-02-01T15:00")
    await async_client.put("/api/v1/users/me", json={"timezone": NY}, headers=auth_headers)
    clock("2027-02-02T15:00")
    again = await async_client.put(
        "/api/v1/users/me", json={"timezone": "Asia/Tokyo", "display_name": "Still saved"}, headers=auth_headers
    )
    assert again.status_code == 200
    body = again.json()
    assert body["timezone"] == NY
    assert body["display_name"] == "Still saved"
    assert body["timezone_change_available_at"] == "2027-02-04T15:00:00Z"


async def test_get_me_never_writes_the_zone(async_client, auth_headers, db_session, test_user):
    await async_client.get("/api/v1/users/me", headers=auth_headers)
    db_session.expire_all()
    await db_session.refresh(test_user)
    assert test_user.timezone is None and test_user.timezone_effective_at is None


async def test_moving_west_after_a_missed_day_does_not_save_the_streak(
    async_client, auth_headers, db_session, test_user, clock
):
    await _zone(db_session, test_user, VN)
    clock("2027-01-29T02:00")  # Jan 29 in Hanoi
    await _award(db_session, test_user, "d1")
    # Jan 30 missed. 06:00 Jan 31 Hanoi = 15:00 Jan 30 Los Angeles.
    clock("2027-01-30T23:00")
    put = await async_client.put("/api/v1/users/me", json={"timezone": LA}, headers=auth_headers)
    assert put.json()["timezone_pending"] is True
    await _award(db_session, test_user, "d3")
    streak = await _streak(db_session, test_user)
    assert (streak.current_streak, streak.last_activity_date) == (1, date(2027, 1, 31))


async def test_reminder_zone_writes_go_to_the_learner_zone(async_client, auth_headers, db_session, test_user, clock):
    clock("2027-02-01T15:00")
    response = await async_client.put(
        "/api/v1/users/me/reminder-preferences", json={"timezone": "Asia/Tokyo"}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["timezone"] == "Asia/Tokyo"
    db_session.expire_all()
    await db_session.refresh(test_user)
    assert test_user.timezone == "Asia/Tokyo"
    preference = await db_session.get(UserReminderPreference, test_user.id)
    assert preference.timezone == "Asia/Tokyo"


# --- AC3: reconciliation ------------------------------------------------------------------


async def test_reconciliation_buckets_by_learner_day(db_session, test_user, clock):
    await _zone(db_session, test_user, VN)
    clock("2026-12-30T18:00")  # 01:00 Dec 31 Hanoi: the UTC date would be Dec 30
    await _award(db_session, test_user, "late-night")
    report = await reconcile_rewards(db_session, test_user.id)
    assert {"reason": "daily_projection_exceeds_ledger"} not in report["unresolved"]
    assert not [r for r in report["projection_repairs"] if r["projection"] == "daily"]


async def test_the_production_default_is_vietnam_after_the_cutover(db_session, test_user, clock, vn_default):
    clock((CUTOVER + timedelta(hours=1)).isoformat()[:16])
    await _award(db_session, test_user, "first")
    daily = (await db_session.scalars(select(DailyActivity).where(DailyActivity.user_id == test_user.id))).one()
    assert daily.activity_date == date(2026, 12, 29)


async def test_reconciliation_finds_a_quest_payment_after_two_zone_changes(db_session, test_user, clock):
    # Claimed in Hanoi; the learner then moved to Los Angeles and on to Tokyo. A key rebuilt
    # from today's clock (previous LA) would read the claim as Jan 9 and propose a second payment.
    await _zone(db_session, test_user, VN)
    claimed_at = at("2027-01-10T02:00")  # 09:00 Jan 10 Hanoi
    db_session.add_all([
        ChallengeRewardClaim(
            user_id=test_user.id, challenge_id="earn_xp", claim_date=at("2027-01-09T17:00"),
            claimed_at=claimed_at, xp_reward=10,
        ),
        XPTransaction(
            user_id=test_user.id, source="daily_challenge", source_id="daily:earn_xp:2027-01-10",
            source_detail="earn_xp", amount=10, base_amount=10, multiplier=1.0,
            created_at=claimed_at + timedelta(seconds=2), learner_day=date(2027, 1, 10),
        ),
    ])
    test_user.total_xp = 10
    test_user.previous_timezone, test_user.timezone = LA, "Asia/Tokyo"
    test_user.timezone_effective_at = at("2027-01-20T00:00")
    await db_session.commit()
    clock("2027-01-25T00:00")
    report = await reconcile_rewards(db_session, test_user.id)
    assert report["ledger_backfills"] == []
    assert report["residual_xp"] == 0


async def test_a_claim_with_no_payment_before_the_cutover_is_keyed_by_its_utc_date(db_session, test_user, clock):
    await _zone(db_session, test_user, VN, since=CUTOVER, previous="UTC")
    db_session.add(
        ChallengeRewardClaim(
            user_id=test_user.id, challenge_id="earn_xp", claim_date=at("2026-12-20T00:00"),
            claimed_at=at("2026-12-20T20:00"), xp_reward=10,
        )
    )
    test_user.total_xp = 10
    await db_session.commit()
    clock("2027-01-05T00:00")
    report = await reconcile_rewards(db_session, test_user.id)
    [backfill] = report["ledger_backfills"]
    assert (backfill["source_id"], backfill["learner_day"]) == ("daily:earn_xp:2026-12-20", "2026-12-20")


async def test_a_new_reminder_preference_starts_in_the_learner_zone(async_client, auth_headers, db_session, test_user, clock):
    await _zone(db_session, test_user, "Asia/Tokyo")
    clock("2027-02-01T15:00")  # 00:00 Feb 2 in Tokyo
    response = await async_client.get("/api/v1/users/me/reminder-preferences", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["timezone"] == "Asia/Tokyo"
    preference = await db_session.get(UserReminderPreference, test_user.id)
    await db_session.refresh(preference)
    assert preference.timezone == "Asia/Tokyo"
    # 09:00 Tokyo is 00:00Z; computed from the real clock, so only the local time is checked.
    local = preference.next_check_at.replace(tzinfo=UTC).astimezone(learner_time._zone("Asia/Tokyo"))
    assert (local.hour, local.minute) == (9, 0)
