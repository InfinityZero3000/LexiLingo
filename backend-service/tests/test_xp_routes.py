"""
Tests for XP API Routes — Phase 3

Tests cover:
- POST /xp/award          — anti-cheat, streak multiplier, daily cap, level-up
- GET  /xp/profile        — user XP/level/streak/history
- GET  /xp/leaderboard    — weekly top users
- Internal helper: calculate_streak_multiplier
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport
import uuid


@pytest.fixture(autouse=True)
def _streak_credit_is_tested_in_test_streak_from_xp():
    with patch("app.services.streak_service.update_user_streak", new=AsyncMock()):
        yield


async def _read_chunks(db_session, user, book_id, n, minutes_ago=120, first=0):
    """Reading chunks already paid on `book_id`, outside the budget windows."""
    from datetime import datetime, timedelta, timezone
    from app.models.games import XPTransaction
    at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    for i in range(first, first + n):
        db_session.add(XPTransaction(
            user_id=user.id, source="book", source_id=f"read:{book_id}:{i}", amount=5,
            base_amount=5, source_detail="reading_time", created_at=at,
        ))
    await db_session.commit()



# ============================================================================
# Fixture: authenticated client with mocked DB and auth
# ============================================================================

@pytest.fixture
async def auth_client():
    """
    Async HTTP client with DB and auth mocked.
    XP endpoints require authentication and DB access.
    """
    from app.main import app
    from app.core.database import get_db
    from app.core.dependencies import get_current_user

    mock_user = MagicMock()
    mock_user.id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    mock_user.username = "testuser"
    mock_user.total_xp = 0
    mock_user.numeric_level = 1

    async def mock_get_db():
        mock_result = MagicMock()
        mock_result.scalar.return_value = 0
        mock_result.scalar_one_or_none.return_value = None
        mock_result.scalars.return_value.all.return_value = []
        mock_result.all.return_value = []

        mock_session = MagicMock()

        async def fake_execute(query):
            return mock_result

        mock_session.execute = fake_execute
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock()
        yield mock_session

    async def mock_get_current_user():
        return mock_user

    app.dependency_overrides[get_db] = mock_get_db
    app.dependency_overrides[get_current_user] = mock_get_current_user

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


BASE = "/api/v1/xp"


# ============================================================================
# Unit Tests — calculate_streak_multiplier
# ============================================================================

class TestCalculateStreakMultiplier:
    """Tests for the streak multiplier helper function."""

    def test_no_streak_returns_1x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(0) == 1.0

    def test_1_day_streak_returns_1x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(1) == 1.0

    def test_2_day_streak_returns_1x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(2) == 1.0

    def test_3_day_streak_returns_1_point_2x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(3) == 1.2

    def test_5_day_streak_returns_1_point_2x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(5) == 1.2

    def test_7_day_streak_returns_1_point_5x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(7) == 1.5

    def test_10_day_streak_returns_1_point_5x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(10) == 1.5

    def test_30_day_streak_returns_2x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(30) == 2.0

    def test_100_day_streak_returns_2x(self):
        from app.services.xp_service import calculate_streak_multiplier
        assert calculate_streak_multiplier(100) == 2.0

    def test_multiplier_is_float(self):
        from app.services.xp_service import calculate_streak_multiplier
        result = calculate_streak_multiplier(7)
        assert isinstance(result, float)

    def test_streak_thresholds_from_constants(self):
        from app.services.xp_service import STREAK_MULTIPLIERS, calculate_streak_multiplier
        for threshold, expected_mult in STREAK_MULTIPLIERS.items():
            assert calculate_streak_multiplier(threshold) == expected_mult


# ============================================================================
# Unit Tests — Constants
# ============================================================================

class TestXPConstants:
    """Tests for XP system constants."""

    def test_there_is_no_daily_xp_cap(self):
        import app.routes.xp as xp_routes
        import app.services.xp_service as xp_service
        assert not hasattr(xp_routes, "DAILY_XP_CAP")
        assert not hasattr(xp_service, "DAILY_XP_CAP")

    def test_min_game_duration_is_positive(self):
        from app.routes.xp import MIN_GAME_DURATION
        assert MIN_GAME_DURATION > 0
        assert MIN_GAME_DURATION == 5

    def test_xp_source_caps_has_core_sources(self):
        from app.services.xp_service import XP_SOURCE_CAPS
        for source in ["game", "news", "youtube"]:
            assert source in XP_SOURCE_CAPS
            assert XP_SOURCE_CAPS[source] > 0

    def test_game_source_cap_is_highest(self):
        from app.services.xp_service import XP_SOURCE_CAPS
        game_cap = XP_SOURCE_CAPS.get("game", 0)
        news_cap = XP_SOURCE_CAPS.get("news", 0)
        assert game_cap > news_cap


# ============================================================================
# Route Tests — POST /xp/award
# ============================================================================

class TestAwardXP:
    """Tests for POST /xp/award endpoint."""

    @pytest.mark.asyncio
    async def test_awards_xp_successfully(self, async_client, auth_headers, db_session, test_user):
        await _read_chunks(db_session, test_user, "gutenberg-1342", 2)
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "book_milestone_gutenberg-1342_50pct", "base_xp": 20, "duration_seconds": 30},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["xp_awarded"] == data["new_total_xp"] == data["daily_xp_today"] == 10
        assert data["base_xp"] == 10
        assert data["multiplier"] == 1.0
        assert data["leveled_up"] is False

    @pytest.mark.asyncio
    async def test_rejects_direct_game_award(self, auth_client: AsyncClient):
        """Game rewards must be issued by the persisted session endpoint."""
        response = await auth_client.post(
            f"{BASE}/award",
            json={
                "source": "game",
                "base_xp": 20,
                "duration_seconds": 3,  # Below MIN_GAME_DURATION=5
            },
        )
        assert response.status_code == 400
        assert "session" in response.json()["error"]["message"].lower()

    @pytest.mark.asyncio
    async def test_requires_base_xp_minimum_1(self, auth_client: AsyncClient):
        """base_xp must be >= 1 (Pydantic validation)."""
        response = await auth_client.post(
            f"{BASE}/award",
            json={"source": "game", "base_xp": 0},
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_requires_base_xp_maximum_200(self, auth_client: AsyncClient):
        """base_xp must be <= 200 (Pydantic validation)."""
        response = await auth_client.post(
            f"{BASE}/award",
            json={"source": "game", "base_xp": 201},
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_award_without_source_id_is_refused(self, async_client, auth_headers):
        # Before: a fresh UUID was minted per call, so every repeat paid again.
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "news", "base_xp": 15, "duration_seconds": 2},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "unknown_content_award"

    @pytest.mark.asyncio
    async def test_free_form_source_id_is_refused(self, async_client, auth_headers):
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "news", "source_id": "anything-at-all", "base_xp": 15},
        )
        assert response.status_code == 422, response.text

    @pytest.mark.asyncio
    async def test_milestone_only_for_books(self, async_client, auth_headers):
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "news", "source_id": "book_milestone_x_50pct", "base_xp": 10},
        )
        assert response.status_code == 422, response.text

    @pytest.mark.asyncio
    async def test_server_prices_a_time_chunk(self, async_client, auth_headers, db_session, test_user):
        from sqlalchemy import select
        from app.models.games import XPTransaction
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "news", "source_id": "read:article-1:0", "base_xp": 200,
                  "source_detail": "anything", "duration_seconds": 9999},
        )
        assert response.status_code == 200, response.text
        assert response.json()["xp_awarded"] == 5
        row = (await db_session.execute(
            select(XPTransaction).where(XPTransaction.user_id == test_user.id)
        )).scalar_one()
        assert (row.source_detail, row.duration_seconds) == ("reading_time", 300)

    @pytest.mark.asyncio
    async def test_replayed_chunk_pays_once(self, async_client, auth_headers):
        body = {"source": "youtube", "source_id": "dQw4w9WgXcQ:0", "base_xp": 5}
        first = await async_client.post(f"{BASE}/award", headers=auth_headers, json=body)
        second = await async_client.post(f"{BASE}/award", headers=auth_headers, json=body)
        assert first.status_code == 200, first.text
        assert second.status_code == 409, second.text

    @pytest.mark.asyncio
    async def test_legacy_podcast_completion_pays_a_chunk(self, async_client, auth_headers):
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "podcast", "source_id": "https://feed.example/ep/1", "base_xp": 20,
                  "duration_seconds": 1800},
        )
        assert response.status_code == 200, response.text
        assert response.json()["xp_awarded"] == 5

    @pytest.mark.asyncio
    async def test_fast_awards_stop_at_the_15_minute_budget(self, async_client, auth_headers):
        # Four awards per 15 minutes: a steady reader sends three.
        statuses = []
        for i in range(8):
            response = await async_client.post(
                f"{BASE}/award", headers=auth_headers,
                json={"source": "news", "source_id": f"read:farm:{i}", "base_xp": 15},
            )
            statuses.append(response.status_code)
        assert statuses[:4] == [200] * 4
        assert set(statuses[4:]) == {429}
        assert response.json()["error"]["details"]["reason"] == "content_budget"

    @pytest.mark.asyncio
    async def test_hourly_budget_counts_older_awards(self, async_client, auth_headers, db_session, test_user):
        from datetime import datetime, timedelta, timezone
        from app.models.games import XPTransaction
        now = datetime.now(timezone.utc)
        for i in range(16):
            db_session.add(XPTransaction(
                user_id=test_user.id, source="book", source_id=f"read:b:{i}", amount=5,
                base_amount=5, created_at=now - timedelta(minutes=20 + 2 * i),
            ))
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:b:99", "base_xp": 5},
        )
        assert response.status_code == 429, response.text

    @pytest.mark.asyncio
    async def test_hourly_budget_sums_xp(self, async_client, auth_headers, db_session, test_user):
        from datetime import datetime, timedelta, timezone
        from app.models.games import XPTransaction
        now = datetime.now(timezone.utc)
        # 6 awards, 120 base XP in the hour, none in the last 15 minutes.
        for i in range(6):
            db_session.add(XPTransaction(
                user_id=test_user.id, source="book", source_id=f"read:b:{i}", amount=20,
                base_amount=20, created_at=now - timedelta(minutes=20 + 5 * i),
            ))
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:b:99", "base_xp": 5},
        )
        assert response.status_code == 429, response.text
        assert response.json()["error"]["details"]["reason"] == "content_budget"

    @pytest.mark.asyncio
    async def test_15_minute_budget_sums_xp(self, async_client, auth_headers, db_session, test_user):
        from datetime import datetime, timezone
        from app.models.games import XPTransaction
        for i in range(2):
            db_session.add(XPTransaction(
                user_id=test_user.id, source="book", source_id=f"quiz:{i}", amount=25,
                base_amount=25, created_at=datetime.now(timezone.utc),
            ))
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:b:99", "base_xp": 5},
        )
        assert response.status_code == 429, response.text

    @pytest.mark.asyncio
    async def test_steady_reading_and_a_milestone_fit_the_budget(self, async_client, auth_headers, db_session, test_user):
        await _read_chunks(db_session, test_user, "gutenberg-1342", 1)
        await _read_chunks(db_session, test_user, "gutenberg-1342", 3, minutes_ago=5, first=1)
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "book_milestone_gutenberg-1342_50pct", "base_xp": 10},
        )
        assert response.status_code == 200, response.text
        assert response.json()["xp_awarded"] == 10

    @pytest.mark.asyncio
    async def test_made_up_book_id_pays_nothing(self, async_client, auth_headers, db_session, test_user):
        from sqlalchemy import func, select
        from app.models.games import XPTransaction
        await _read_chunks(db_session, test_user, "farm-123abc", 12)
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "book_milestone_farm-123abc_50pct", "base_xp": 10},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "unknown_content_award"
        paid = await db_session.scalar(select(func.count(XPTransaction.id)).where(
            XPTransaction.source_id.like("book_milestone_%")))
        assert paid == 0

    @pytest.mark.asyncio
    async def test_milestone_needs_reading_time_on_that_book(self, async_client, auth_headers, db_session, test_user):
        await _read_chunks(db_session, test_user, "gutenberg-11", 1)
        await _read_chunks(db_session, test_user, "gutenberg-12", 2)
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "book_milestone_gutenberg-11_50pct", "base_xp": 10},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "milestone_not_reached"

    @pytest.mark.asyncio
    async def test_milestone_pays_once(self, async_client, auth_headers, db_session, test_user):
        await _read_chunks(db_session, test_user, "gutenberg-11", 2)
        body = {"source": "book", "source_id": "book_milestone_gutenberg-11_50pct", "base_xp": 10}
        first = await async_client.post(f"{BASE}/award", headers=auth_headers, json=body)
        second = await async_client.post(f"{BASE}/award", headers=auth_headers, json=body)
        assert first.status_code == 200, first.text
        assert second.status_code == 409, second.text

    @pytest.mark.asyncio
    async def test_completion_needs_the_half_way_milestone(self, async_client, auth_headers, db_session, test_user):
        await _read_chunks(db_session, test_user, "gutenberg-11", 3)
        done = {"source": "book", "source_id": "book_milestone_gutenberg-11_100pct", "base_xp": 20}
        early = await async_client.post(f"{BASE}/award", headers=auth_headers, json=done)
        assert early.status_code == 422, early.text
        assert early.json()["error"]["details"]["reason"] == "milestone_not_reached"
        half = await async_client.post(f"{BASE}/award", headers=auth_headers, json={
            "source": "book", "source_id": "book_milestone_gutenberg-11_50pct", "base_xp": 10})
        assert half.status_code == 200, half.text
        short = await async_client.post(f"{BASE}/award", headers=auth_headers, json=done)
        assert short.json()["error"]["details"]["reason"] == "milestone_not_reached"
        await _read_chunks(db_session, test_user, "gutenberg-11", 1, first=3)
        late = await async_client.post(f"{BASE}/award", headers=auth_headers, json=done)
        assert late.status_code == 200, late.text
        assert late.json()["xp_awarded"] == 20

    @pytest.mark.asyncio
    async def test_streak_multiplier_applied(self, async_client, auth_headers, db_session, test_user):
        from datetime import datetime, timezone
        from app.models.progress import Streak
        db_session.add(Streak(
            user_id=test_user.id, current_streak=7, longest_streak=7,
            last_activity_date=datetime.now(timezone.utc).date(),
        ))
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:gutenberg-1342:0", "base_xp": 20},
        )
        assert response.status_code == 200, response.text
        assert response.json()["multiplier"] == 1.5
        assert response.json()["xp_awarded"] == int(5 * 1.5)

    @pytest.mark.asyncio
    async def test_a_day_past_500_xp_keeps_earning(self, async_client, auth_headers, db_session, test_user):
        from datetime import datetime, timezone
        from app.models.games import XPTransaction
        from app.models.progress import DailyActivity
        test_user.total_xp = 500
        db_session.add(XPTransaction(user_id=test_user.id, source="lesson", amount=500, base_amount=500))
        db_session.add(DailyActivity(user_id=test_user.id, activity_date=datetime.now(timezone.utc).date(), xp_earned=500))
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:gutenberg-1342:0", "base_xp": 20},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["xp_awarded"] == 5
        assert data["daily_cap_remaining"] is None

    @pytest.mark.asyncio
    async def test_level_up_is_reported(self, async_client, auth_headers, db_session, test_user):
        test_user.total_xp = 98
        test_user.numeric_level = 1
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/award", headers=auth_headers,
            json={"source": "book", "source_id": "read:gutenberg-1342:0", "base_xp": 20},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["leveled_up"] is True
        assert data["new_level"] == 2
        assert "level" in data["message"].lower()


# ============================================================================
# Route Tests — GET /xp/profile
# ============================================================================

class TestXPProfile:
    """Tests for GET /xp/profile endpoint."""

    @pytest.mark.asyncio
    async def test_returns_profile_structure(self, auth_client: AsyncClient):
        with patch("app.routes.xp._get_streak_days", new_callable=AsyncMock) as mock_streak, \
             patch("app.routes.xp.get_numeric_level_progress") as mock_level_info:
            mock_streak.return_value = 3
            mock_level_info.return_value = MagicMock(
                numeric_level=1,
                level_progress_percent=10.0,
                xp_for_next_level=90,
                current_xp_in_level=10,
            )

            response = await auth_client.get(f"{BASE}/profile")

        assert response.status_code == 200
        data = response.json()
        required_fields = [
            "user_id", "total_xp", "numeric_level", "level_progress_percent",
            "xp_for_next_level", "current_xp_in_level",
            "daily_xp_today", "daily_cap_remaining",
            "streak_days", "best_streak", "recent_transactions",
        ]
        for field in required_fields:
            assert field in data, f"Missing field: {field}"

    @pytest.mark.asyncio
    async def test_profile_reports_no_daily_cap(self, auth_client: AsyncClient):
        with patch("app.routes.xp.get_daily_activity_xp", new_callable=AsyncMock, return_value=200), \
             patch("app.routes.xp._get_streak_days", new_callable=AsyncMock) as mock_streak, \
             patch("app.routes.xp.get_numeric_level_progress") as mock_level_info:

            mock_streak.return_value = 0
            mock_level_info.return_value = MagicMock(
                numeric_level=1,
                level_progress_percent=0.0,
                xp_for_next_level=100,
                current_xp_in_level=0,
            )

            response = await auth_client.get(f"{BASE}/profile")

        assert response.status_code == 200
        data = response.json()
        assert data["daily_xp_today"] == 200
        assert data["daily_cap_remaining"] is None

    @pytest.mark.asyncio
    async def test_recent_transactions_is_list(self, auth_client: AsyncClient):
        with patch("app.routes.xp._get_streak_days", new_callable=AsyncMock) as mock_streak, \
             patch("app.routes.xp.get_numeric_level_progress") as mock_level_info:
            mock_streak.return_value = 0
            mock_level_info.return_value = MagicMock(
                numeric_level=1,
                level_progress_percent=0.0,
                xp_for_next_level=100,
                current_xp_in_level=0,
            )

            response = await auth_client.get(f"{BASE}/profile")

        assert response.status_code == 200
        assert isinstance(response.json()["recent_transactions"], list)


# ============================================================================
# Route Tests — GET /xp/leaderboard
# ============================================================================

class TestLeaderboard:
    """Tests for GET /xp/leaderboard endpoint."""

    @pytest.mark.asyncio
    async def test_returns_leaderboard_structure(self, auth_client: AsyncClient):
        response = await auth_client.get(f"{BASE}/leaderboard")
        assert response.status_code == 200
        data = response.json()
        assert "entries" in data
        assert "current_user" in data
        assert "week_start" in data
        assert isinstance(data["entries"], list)

    @pytest.mark.asyncio
    async def test_current_user_has_required_fields(self, auth_client: AsyncClient):
        response = await auth_client.get(f"{BASE}/leaderboard")
        assert response.status_code == 200
        current = response.json()["current_user"]
        assert "user_id" in current
        assert "username" in current
        assert "total_xp" in current
        assert "weekly_xp" in current
        assert "rank" in current

    @pytest.mark.asyncio
    async def test_limit_parameter_accepted(self, auth_client: AsyncClient):
        response = await auth_client.get(f"{BASE}/leaderboard?limit=10")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_entries_have_required_fields(self, auth_client: AsyncClient):
        response = await auth_client.get(f"{BASE}/leaderboard")
        assert response.status_code == 200
        for entry in response.json()["entries"]:
            assert "rank" in entry
            assert "user_id" in entry
            assert "username" in entry
            assert "total_xp" in entry
            assert "weekly_xp" in entry
            assert entry["display_name"]
