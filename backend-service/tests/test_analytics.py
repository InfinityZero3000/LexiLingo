"""Tests for Phase 1 dashboard analytics API."""

import pytest
from datetime import datetime, timedelta
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.core.database import get_db
from app.core.security import create_access_token, get_password_hash
from app.models.rbac import Role
from app.models.user import User

from datetime import timezone
from app.models.course import Course, Lesson, Unit
from app.models.progress import LessonAttempt

@pytest.fixture
async def admin_token(db_session):
    """Create admin user directly in DB and return JWT token.

    Bypasses HTTP registration to avoid session-isolation issues between the
    test db_session and the app's own get_db connection pool.  Both share the
    same physical database in CI, so we override get_db to ensure the request
    handlers see the same session (and therefore the committed user + role).
    """
    admin_role = Role(
        name="Admin", slug="admin", level=1,
        description="Admin role", is_system=True, is_active=True,
    )
    db_session.add(admin_role)
    await db_session.commit()
    await db_session.refresh(admin_role)
    from tests.conftest import seed_admin_permissions
    await seed_admin_permissions(db_session)

    admin_user = User(
        email="test_admin@test.com",
        username="testadmin",
        hashed_password=get_password_hash("testpass123"),
        display_name="Test Admin",
        is_active=True,
        is_verified=True,
        role_id=admin_role.id,
    )
    db_session.add(admin_user)
    await db_session.commit()
    await db_session.refresh(admin_user)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    access_token = create_access_token(data={"sub": str(admin_user.id), "amr": "google"})
    yield access_token

    app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
class TestDashboardAnalytics:
    async def test_get_kpis(self, admin_token):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/admin/analytics/dashboard/kpis",
                headers={"Authorization": f"Bearer {admin_token}"},
            )

            assert response.status_code == 200
            data = response.json()
            assert "kpis" in data
            kpis = data["kpis"]
            assert "total_users" in kpis
            assert "active_users_7d" in kpis
            assert isinstance(kpis["total_users"], int)
            assert isinstance(kpis["active_users_7d"], int)

    async def test_get_user_growth(self, admin_token):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/admin/analytics/dashboard/user-growth?days=7",
                headers={"Authorization": f"Bearer {admin_token}"},
            )

            assert response.status_code == 200
            data = response.json()
            assert "data" in data
            assert isinstance(data["data"], list)

            if data["data"]:
                item = data["data"][0]
                assert "date" in item
                assert "new_users" in item
                assert "total_users" in item
                datetime.fromisoformat(item["date"])

    async def test_unauthorized_access(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/admin/analytics/dashboard/kpis")
            assert response.status_code == 401

@pytest.mark.asyncio
class TestContentAnalytics:
    async def test_get_content_performance(self, admin_token):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/admin/analytics/content-performance",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "courses" in data
            assert "lessons" in data

    async def test_content_performance_reports_measured_scores_and_times(
        self, async_client, admin_headers, db_session
    ):
        course = Course(title="Measured", language="en", level="A1", is_published=True)
        db_session.add(course)
        await db_session.flush()
        unit = Unit(course_id=course.id, title="U", order_index=0)
        db_session.add(unit)
        await db_session.flush()
        lesson = Lesson(course_id=course.id, unit_id=unit.id, title="L", order_index=0, lesson_type="lesson")
        learner = User(email="measured@example.com", username="measured", hashed_password="x")
        db_session.add_all([lesson, learner])
        await db_session.flush()
        now = datetime.now(timezone.utc)
        for score, passed, minutes, done in ((90, True, 4, now), (50, False, 2, now), (0, False, 0, None)):
            db_session.add(LessonAttempt(user_id=learner.id, lesson_id=lesson.id, score=score, passed=passed,
                                         time_spent_ms=minutes * 60_000, finished_at=done))
        await db_session.commit()

        data = (await async_client.get(
            "/api/v1/admin/analytics/content-performance", headers=admin_headers
        )).json()

        measured = next(c for c in data["courses"] if c["course_title"] == "Measured")
        assert (measured["avg_score"], measured["avg_time_minutes"]) == (70.0, 3.0)
        # The unfinished sitting counts for nothing.
        assert data["lessons"] == [{"lesson_id": str(lesson.id), "lesson_title": "L",
                                    "attempts": 2, "completions": 1, "avg_score": 70.0}]

    async def test_get_vocabulary_effectiveness(self, admin_token):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/admin/analytics/vocabulary-effectiveness",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "total_words" in data
            assert "hardest_words" in data
            assert isinstance(data["hardest_words"], list)


class TestLearningOutcomes:
    URL = "/api/v1/admin/analytics/learning-outcomes"

    async def _learner(self, db_session, name: str, role_slug: str | None = None) -> User:
        role_id = None
        if role_slug:
            role = Role(name=role_slug, slug=role_slug, level=9, description="r",
                        is_system=False, is_active=True)
            db_session.add(role)
            await db_session.flush()
            role_id = role.id
        user = User(email=f"{name}@example.com", username=name, hashed_password="x",
                    is_active=True, role_id=role_id)
        db_session.add(user)
        await db_session.flush()
        return user

    def _event(self, user, concept, days_ago, outcome="correct", source="lesson_answer", fmt=None, payload=None):
        import hashlib

        from app.models.learner_state import LearnerObservationEvent

        at = datetime.now(timezone.utc) - timedelta(days=days_ago)
        return LearnerObservationEvent(
            event_id=hashlib.sha256(f"{user.id}{concept}{days_ago}{source}".encode()).hexdigest(),
            user_id=user.id, concept_id=concept, outcome=outcome, confidence=1.0,
            observed_at=at, source=source, question_format=fmt, payload=payload, status="applied",
        )

    async def test_reports_delayed_retention_and_excludes_test_and_seed_accounts(self, async_client, admin_headers, db_session):
        real = await self._learner(db_session, "real")
        bot = await self._learner(db_session, "bot", role_slug="test")
        seeded = await self._learner(db_session, "seeded")
        seeded.email = "seeded@lexilingo.test"
        for user in (real, bot, seeded):
            db_session.add_all([
                self._event(user, "grammar:a", 20),
                self._event(user, "grammar:a", 10, outcome="incorrect"),
                self._event(user, "grammar:b", 20, source="chat"),
                self._event(user, "grammar:b", 10, source="chat"),
                self._event(user, "grammar:c", 20, source="vocab_review", fmt="self_grade"),
                self._event(user, "grammar:c", 10, source="vocab_review", fmt="self_grade"),
            ])
        await db_session.commit()

        data = (await async_client.get(self.URL, headers=admin_headers)).json()

        assert (data["learners"], data["active_learners"], data["observations"]) == (1, 1, 6)
        assert {k: data["delayed_retention"][k] for k in ("n", "correct", "unknown", "learners")} == {
            "n": 1, "correct": 0, "unknown": 0, "learners": 1,
        }
        assert len(data["weekly"]) == 1 and data["weekly"][0]["learners"] == 1
        assert data["err_k"] == {"1": 0.0, "2": 1.0}
        assert data["source_data_since"] is not None
        assert data["productive_grading"]["n"] == 0
        assert data["productive_grading"]["abstain_rate"] is None

    async def test_review_in_the_window_counts_against_an_observation_before_it(self, async_client, admin_headers, db_session):
        user = await self._learner(db_session, "edge")
        db_session.add_all([self._event(user, "grammar:a", 40), self._event(user, "grammar:a", 10)])
        await db_session.commit()
        since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()

        data = (await async_client.get(self.URL, params={"since": since}, headers=admin_headers)).json()

        assert data["observations"] == 1
        assert data["delayed_retention"]["n"] == 1

    async def test_legacy_rows_without_any_source_are_unknown(self, async_client, admin_headers, db_session):
        user = await self._learner(db_session, "legacy")
        db_session.add_all([
            self._event(user, "grammar:a", 20, source=None),
            self._event(user, "grammar:a", 10, source=None),
        ])
        await db_session.commit()

        data = (await async_client.get(self.URL, headers=admin_headers)).json()

        assert data["delayed_retention"]["n"] == 0
        assert data["delayed_retention"]["unknown"] == 1
        assert data["delayed_retention"]["rate"] is None
        assert data["source_data_since"] is None

    async def test_rejects_an_empty_or_reversed_window(self, async_client, admin_headers):
        response = await async_client.get(
            self.URL, params={"since": "2026-12-01T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
            headers=admin_headers,
        )
        assert response.status_code == 422

    async def test_non_admin_is_forbidden(self, async_client, auth_headers):
        assert (await async_client.get(self.URL, headers=auth_headers)).status_code == 403
