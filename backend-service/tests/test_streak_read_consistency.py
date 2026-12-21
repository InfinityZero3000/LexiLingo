"""All streak surfaces project the same UTC day without rewriting history."""

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.cache import build_cache_key
from app.models.progress import DailyActivity, Streak
from app.routes import progress
from app.routes.learner_card import get_learner_card
from app.services import streak_service, streak_state
from app.services.streak_state import effective_streak_days


SURFACES = (
    ("/api/v1/xp/profile", lambda body: body["streak_days"]),
    ("/api/v1/progress/streak", lambda body: body["data"]["current_streak"]),
    ("/api/v1/progress/me", lambda body: body["data"]["summary"]["current_streak"]),
    ("/api/v1/progress/weekly", lambda body: body["data"]["current_streak"]),
    ("/api/v1/users/me/stats", lambda body: body["data"]["current_streak"]),
)


def _stored_streak(user, last_activity_date):
    return Streak(
        user_id=user.id,
        current_streak=7,
        longest_streak=12,
        total_days_active=20,
        last_activity_date=last_activity_date,
        freeze_count=1,
        previous_streak=4,
        restores_used_this_month=1,
        last_restore_date=datetime.now(timezone.utc).date(),
    )


@pytest.mark.parametrize(
    ("days_ago", "expected"),
    [(0, 7), (1, 7), (2, 0), (40, 0), (None, 0), (-1, 0)],
    ids=["today", "yesterday", "expired", "long-expired", "missing-date", "future-date"],
)
async def test_streak_surfaces_agree_and_preserve_history(
    days_ago, expected, async_client, auth_headers, test_user, db_session
):
    today = datetime.now(timezone.utc).date()
    last_activity = None if days_ago is None else today - timedelta(days=days_ago)
    row = _stored_streak(test_user, last_activity)
    db_session.add(row)
    await db_session.commit()

    for url, read_streak in SURFACES:
        response = await async_client.get(url, headers=auth_headers)
        assert response.status_code == 200, (url, response.text)
        assert read_streak(response.json()) == expected, url

    # Display expiration must not spend a freeze or overwrite restorable history.
    await db_session.refresh(row)
    assert (
        row.current_streak,
        row.longest_streak,
        row.total_days_active,
        row.last_activity_date,
        row.freeze_count,
        row.previous_streak,
        row.restores_used_this_month,
    ) == (7, 12, 20, last_activity, 1, 4, 1)


async def test_missing_streak_displays_zero_everywhere(
    async_client, auth_headers, test_user, db_session
):
    for url, read_streak in SURFACES:
        response = await async_client.get(url, headers=auth_headers)
        assert response.status_code == 200, (url, response.text)
        assert read_streak(response.json()) == 0, url


@pytest.fixture
def response_cache(monkeypatch):
    """Replace only the external cache, retaining the real PostgreSQL routes."""
    entries = {}

    async def get_cached(key):
        return deepcopy(entries.get(key))

    async def set_cached(key, value, ttl):
        entries[key] = deepcopy(value)

    async def delete_cached(key):
        entries.pop(key, None)

    monkeypatch.setattr(progress, "delete_cached", delete_cached)
    monkeypatch.setattr(streak_service, "delete_cached", delete_cached)
    monkeypatch.setattr(progress, "get_cached", get_cached)
    monkeypatch.setattr(progress, "set_cached", set_cached)
    return entries


@pytest.mark.parametrize(("url", "read_streak", "prefix"), [
    (*SURFACES[1], "progress_streak"),
    (*SURFACES[2], "progress_me"),
])
async def test_cached_streak_expires_at_utc_day_boundary(
    url, read_streak, prefix, async_client, auth_headers, test_user, db_session,
    response_cache, monkeypatch,
):
    today = datetime.now(timezone.utc).date()
    clock = [today]
    monkeypatch.setattr(streak_state, "utc_today", lambda: clock[0])
    monkeypatch.setattr(progress, "utc_today", lambda: clock[0])
    row = _stored_streak(test_user, today - timedelta(days=1))
    db_session.add(row)
    await db_session.commit()

    first = await async_client.get(url, headers=auth_headers)
    assert first.status_code == 200, first.text
    assert read_streak(first.json()) == 7
    cache_key = build_cache_key(prefix, user_id=str(test_user.id))
    # Previous workers and rollback can still deserialize the public payload.
    assert response_cache[cache_key] == first.json()["data"]
    assert response_cache[f"{cache_key}:utc_date"] == today.isoformat()
    cached = deepcopy(response_cache[cache_key])

    clock[0] += timedelta(days=1)
    second = await async_client.get(url, headers=auth_headers)
    assert second.status_code == 200, second.text
    assert read_streak(second.json()) == 0
    assert response_cache[cache_key] != cached
    assert response_cache[f"{cache_key}:utc_date"] == clock[0].isoformat()
    assert "utc_date" not in second.json()["data"]
    await db_session.refresh(row)
    assert (row.current_streak, row.freeze_count) == (7, 1)


@pytest.mark.parametrize(("url", "read_streak", "prefix"), [
    (*SURFACES[1], "progress_streak"),
    (*SURFACES[2], "progress_me"),
])
async def test_legacy_unversioned_cache_cannot_serve_an_expired_streak(
    url, read_streak, prefix, async_client, auth_headers, test_user, db_session,
    response_cache,
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today)
    db_session.add(row)
    await db_session.commit()
    first = await async_client.get(url, headers=auth_headers)
    assert first.status_code == 200, first.text
    assert read_streak(first.json()) == 7

    # Simulate a payload written by the previous release, still within its TTL.
    cache_key = build_cache_key(prefix, user_id=str(test_user.id))
    response_cache[cache_key] = first.json()["data"]
    response_cache.pop(f"{cache_key}:utc_date", None)
    row.last_activity_date = today - timedelta(days=2)
    await db_session.commit()

    response = await async_client.get(url, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert read_streak(response.json()) == 0


async def test_expired_read_does_not_consume_freeze_but_real_activity_does(
    async_client, auth_headers, test_user, db_session, response_cache
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today - timedelta(days=2))
    db_session.add(row)
    await db_session.commit()

    before = await async_client.get("/api/v1/progress/streak", headers=auth_headers)
    assert before.status_code == 200, before.text
    assert before.json()["data"]["current_streak"] == 0
    assert before.json()["data"]["freeze_count"] == 1
    summary = await async_client.get("/api/v1/progress/me", headers=auth_headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["data"]["summary"]["current_streak"] == 0
    unchanged = await async_client.post("/api/v1/progress/streak/update", headers=auth_headers)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["data"]["current_streak"] == 0
    await db_session.refresh(row)
    assert (row.current_streak, row.freeze_count) == (7, 1)

    db_session.add(DailyActivity(user_id=test_user.id, activity_date=today, vocabulary_reviewed=1))
    await db_session.commit()
    updated = await async_client.post("/api/v1/progress/streak/update", headers=auth_headers)
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert (data["current_streak"], data["freeze_count"], data["streak_saved"]) == (8, 0, True)
    for url, read_streak in SURFACES:
        response = await async_client.get(url, headers=auth_headers)
        assert response.status_code == 200, (url, response.text)
        assert read_streak(response.json()) == 8, url


@pytest.mark.parametrize(("stored", "expected"), [(None, 0), (0, 0), (-4, 0), (7, 7)])
def test_effective_streak_never_returns_a_negative_or_missing_counter(stored, expected):
    today = date(2026, 12, 4)
    assert effective_streak_days(stored, today, today=today) == expected


async def test_restore_after_resuming_activity_remains_visible_on_every_surface(
    async_client, auth_headers, test_user, db_session, response_cache
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today)
    row.current_streak = 1
    row.previous_streak = 7
    db_session.add(row)
    db_session.add(DailyActivity(user_id=test_user.id, activity_date=today, vocabulary_reviewed=1))
    await db_session.commit()

    before = await async_client.get("/api/v1/progress/streak", headers=auth_headers)
    assert before.status_code == 200, before.text
    assert before.json()["data"]["restores_used_this_month"] == 1
    summary = await async_client.get("/api/v1/progress/me", headers=auth_headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["data"]["summary"]["current_streak"] == 1
    restored = await async_client.post("/api/v1/progress/streak/restore", headers=auth_headers)
    assert restored.status_code == 200, restored.text
    data = restored.json()["data"]
    assert (data["current_streak"], data["previous_streak"], data["restores_used_this_month"]) == (8, 0, 2)
    for url, read_streak in SURFACES:
        response = await async_client.get(url, headers=auth_headers)
        assert response.status_code == 200, (url, response.text)
        assert read_streak(response.json()) == 8, url
    await db_session.refresh(row)
    assert (row.current_streak, row.freeze_count, row.restores_used_this_month) == (8, 1, 2)


@pytest.mark.parametrize(("url", "read_streak", "prefix"), [
    (*SURFACES[1], "progress_streak"),
    (*SURFACES[2], "progress_me"),
])
async def test_payload_invalidation_reloads_even_when_date_marker_remains(
    url, read_streak, prefix, async_client, auth_headers, test_user, db_session,
    response_cache,
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today)
    db_session.add(row)
    await db_session.commit()
    first = await async_client.get(url, headers=auth_headers)
    assert first.status_code == 200, first.text
    assert read_streak(first.json()) == 7
    cache_key = build_cache_key(prefix, user_id=str(test_user.id))

    row.last_activity_date = today - timedelta(days=2)
    await db_session.commit()
    cached = await async_client.get(url, headers=auth_headers)
    assert cached.status_code == 200, cached.text
    assert read_streak(cached.json()) == 7
    # Activity writers delete the existing payload key, retaining its sidecar.
    response_cache.pop(cache_key)
    assert response_cache[f"{cache_key}:utc_date"] == today.isoformat()
    reloaded = await async_client.get(url, headers=auth_headers)
    assert reloaded.status_code == 200, reloaded.text
    assert read_streak(reloaded.json()) == 0


async def test_manual_freeze_invalidates_both_cached_streak_surfaces(
    async_client, auth_headers, test_user, db_session, response_cache
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today - timedelta(days=2))
    db_session.add(row)
    await db_session.commit()

    for url, read_streak in (SURFACES[1], SURFACES[2]):
        before = await async_client.get(url, headers=auth_headers)
        assert before.status_code == 200, before.text
        assert read_streak(before.json()) == 0
    for prefix in ("progress_streak", "progress_me"):
        assert build_cache_key(prefix, user_id=str(test_user.id)) in response_cache

    # Exercise existing freeze eligibility, without changing its business rule.
    frozen = await async_client.post("/api/v1/progress/streak/freeze", headers=auth_headers)
    assert frozen.status_code == 200, frozen.text
    data = frozen.json()["data"]
    assert (data["current_streak"], data["freeze_count"], data["freeze_used"]) == (7, 0, True)
    for prefix in ("progress_streak", "progress_me"):
        assert build_cache_key(prefix, user_id=str(test_user.id)) not in response_cache
    for url, read_streak in SURFACES:
        response = await async_client.get(url, headers=auth_headers)
        assert response.status_code == 200, (url, response.text)
        assert read_streak(response.json()) == 7, url
    await db_session.refresh(row)
    assert (row.last_activity_date, row.freeze_count, row.current_streak) == (today, 0, 7)


@pytest.mark.parametrize("days_ago", [3, 30])
async def test_a_freeze_cannot_revive_a_streak_that_ended(
    days_ago, async_client, auth_headers, test_user, db_session, response_cache
):
    row = _stored_streak(test_user, datetime.now(timezone.utc).date() - timedelta(days=days_ago))
    db_session.add(row)
    await db_session.commit()

    response = await async_client.post("/api/v1/progress/streak/freeze", headers=auth_headers)

    assert response.status_code == 400, response.text
    await db_session.refresh(row)
    assert row.freeze_count == 1


async def test_a_freeze_keeps_the_streak_but_not_the_daily_reward(
    async_client, auth_headers, test_user, db_session, response_cache
):
    today = datetime.now(timezone.utc).date()
    db_session.add(_stored_streak(test_user, today - timedelta(days=1)))
    await db_session.commit()
    claim = "/api/v1/progress/streak/claim-daily-reward"

    assert (await async_client.post("/api/v1/progress/streak/freeze", headers=auth_headers)).status_code == 200
    streak = (await async_client.get("/api/v1/progress/streak", headers=auth_headers)).json()["data"]
    assert streak["current_streak"] == 7 and streak["is_daily_reward_available"] is False
    assert (await async_client.post(claim, headers=auth_headers)).status_code == 400

    db_session.add(DailyActivity(user_id=test_user.id, activity_date=today, xp_earned=5))
    await db_session.commit()
    assert (await async_client.post(claim, headers=auth_headers)).status_code == 200


async def test_restore_never_shortens_the_current_streak(
    async_client, auth_headers, test_user, db_session, response_cache
):
    row = _stored_streak(test_user, datetime.now(timezone.utc).date())
    row.current_streak, row.previous_streak = 40, 5
    db_session.add(row)
    await db_session.commit()

    offered = (await async_client.get("/api/v1/progress/streak", headers=auth_headers)).json()["data"]
    response = await async_client.post("/api/v1/progress/streak/restore", headers=auth_headers)

    assert offered["can_restore"] is False
    assert response.status_code == 400, response.text
    await db_session.refresh(row)
    assert (row.current_streak, row.restores_used_this_month) == (40, 1)


@pytest.mark.parametrize(("days_ago", "expected"), [(1, 7), (2, 0)])
async def test_lexi_never_mentions_a_streak_that_ended(
    days_ago, expected, test_user, db_session
):
    today = datetime.now(timezone.utc).date()
    db_session.add(_stored_streak(test_user, today - timedelta(days=days_ago)))
    await db_session.commit()

    card = await get_learner_card(str(test_user.id), "test", db_session)

    assert card["streak_days"] == expected


async def test_restore_needs_a_live_streak_and_does_not_spend_one(
    async_client, auth_headers, test_user, db_session, response_cache
):
    row = _stored_streak(test_user, datetime.now(timezone.utc).date() - timedelta(days=5))
    row.current_streak, row.previous_streak = 2, 10
    db_session.add(row)
    await db_session.commit()

    offered = (await async_client.get("/api/v1/progress/streak", headers=auth_headers)).json()["data"]
    response = await async_client.post("/api/v1/progress/streak/restore", headers=auth_headers)

    assert offered["can_restore"] is False
    assert response.status_code == 400, response.text
    await db_session.refresh(row)
    assert (row.previous_streak, row.restores_used_this_month) == (10, 1)


async def test_reading_a_new_month_shows_a_fresh_quota_without_writing(
    async_client, auth_headers, test_user, db_session, response_cache
):
    today = datetime.now(timezone.utc).date()
    row = _stored_streak(test_user, today)
    row.last_restore_date = today - timedelta(days=40)
    row.restores_used_this_month = 3
    db_session.add(row)
    await db_session.commit()

    shown = (await async_client.get("/api/v1/progress/streak", headers=auth_headers)).json()["data"]

    assert (shown["restores_used_this_month"], shown["restores_remaining"]) == (0, 3)
    await db_session.refresh(row)
    assert row.restores_used_this_month == 3
