from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.games import XPTransaction
from app.models.progress import (
    DailyActivity,
    LessonAttempt,
    LessonCompletion,
    UserCourseProgress,
    UserProgress,
)
from app.models.rbac import Role
from app.models.user import User

URL = "/api/v1/admin/analytics/dashboard/activation-funnel"


@pytest.fixture
async def admin_headers(db_session):
    from tests.conftest import seed_admin_permissions

    role = Role(name="Admin", slug="admin", level=1, description="Admin", is_system=True, is_active=True)
    db_session.add(role)
    await db_session.commit()
    await seed_admin_permissions(db_session)
    admin = User(
        email="funnel_admin@corp.com", username="funneladmin", hashed_password=get_password_hash("x" * 12),
        is_active=True, is_verified=True, role_id=role.id, created_at=datetime.now(timezone.utc) - timedelta(days=400),
    )
    db_session.add(admin)
    await db_session.commit()
    await db_session.refresh(admin)

    async def override():
        yield db_session

    app.dependency_overrides[get_db] = override
    yield {"Authorization": f"Bearer {create_access_token(data={'sub': str(admin.id), 'amr': 'google'})}"}
    app.dependency_overrides.pop(get_db, None)


def make_user(name: str, days_ago: int, *, domain: str = "gmail.com", **kw) -> User:
    return User(
        email=f"{name}@{domain}", username=name, hashed_password="x",
        created_at=datetime.now(timezone.utc) - timedelta(days=days_ago), **kw,
    )


async def get(headers, days: int = 90) -> dict:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get(f"{URL}?days={days}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def xp_on(user: User, day, source: str = "lesson", hour: int = 12) -> XPTransaction:
    return XPTransaction(
        user_id=user.id, source=source, source_id=f"{source}-{day}", amount=10, base_amount=10,
        created_at=datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc),
    )


def step(body: dict, key: str) -> dict:
    return next(s for s in body["steps"] if s["key"] == key)


@pytest.mark.asyncio
async def test_requires_admin(db_session):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get(URL)).status_code == 401


@pytest.mark.asyncio
async def test_funnel_counts_each_step_and_excludes_seed_accounts(db_session, admin_headers, test_lesson, test_course):
    unverified = make_user("unverified", 10)
    emailed = make_user("emailed", 10, is_verified=True, provider=["local"])
    googler = make_user("googler", 10, is_verified=True, provider=["google"], is_onboarding_completed=True)
    learner = make_user("learner", 10, is_verified=True, provider=["google"], is_onboarding_completed=True)
    finisher = make_user("finisher", 10, is_verified=True, provider=["local", "google"], is_onboarding_completed=True)
    old = make_user("old", 200, is_verified=True)
    seeds = [
        make_user("demo_1", 10, domain="lexilingo.dev", is_verified=True),
        make_user("seed_1", 10, domain="lexilingo.test", is_verified=True, is_onboarding_completed=True),
    ]
    db_session.add_all([unverified, emailed, googler, learner, finisher, old, *seeds])
    await db_session.commit()

    lid, cid = test_lesson.id, test_course.id
    db_session.add_all([
        UserCourseProgress(user_id=learner.id, course_id=cid),
        UserCourseProgress(user_id=finisher.id, course_id=cid),
        UserCourseProgress(user_id=seeds[1].id, course_id=cid),
        UserProgress(user_id=learner.id, lesson_id=lid, course_id=cid, status="in_progress"),
        UserProgress(user_id=finisher.id, lesson_id=lid, course_id=cid, status="not_started"),
        LessonCompletion(user_id=finisher.id, lesson_id=lid, is_passed=True),
    ])
    await db_session.commit()

    body = await get(admin_headers)
    counts = {s["key"]: s["count"] for s in body["steps"]}
    assert counts == {
        "signed_up": 5,
        "email_verified": 4,
        "onboarding_completed": 3,
        "enrolled": 2,
        "lesson_started": 1,
        "lesson_completed": 1,
    }
    verified = step(body, "email_verified")
    assert verified["breakdown"] == {"with_google_provider": 3, "without_google_provider": 1}
    assert step(body, "lesson_started")["pct_of_first"] == 20.0
    assert step(body, "lesson_completed")["pct_of_previous"] == 100.0
    assert step(body, "signed_up")["pct_of_previous"] is None
    assert all(s["definition"] for s in body["steps"])


@pytest.mark.asyncio
async def test_window_excludes_older_signups(db_session, admin_headers):
    db_session.add_all([make_user("recent", 3), make_user("ancient", 120)])
    await db_session.commit()
    assert step(await get(admin_headers, 90), "signed_up")["count"] == 1
    assert step(await get(admin_headers, 200), "signed_up")["count"] == 2


@pytest.mark.asyncio
async def test_empty_window(db_session, admin_headers):
    body = await get(admin_headers)
    assert body["cohorts"] == []
    assert step(body, "signed_up")["count"] == 0
    assert step(body, "signed_up")["pct_of_first"] is None


@pytest.mark.asyncio
async def test_retention_uses_exact_day_and_null_for_immature(db_session, admin_headers):
    today = datetime.now(timezone.utc).date()
    mature = [make_user(f"m{i}", 40) for i in range(2)]
    young = make_user("young", 0)
    seed = make_user("seedret", 40, domain="lexilingo.test")
    db_session.add_all([*mature, young, seed])
    await db_session.commit()
    signup = (today - timedelta(days=40))
    db_session.add_all([
        xp_on(mature[0], signup + timedelta(days=1)),
        xp_on(mature[0], signup + timedelta(days=30)),
        xp_on(mature[1], signup + timedelta(days=2)),
        xp_on(seed, signup + timedelta(days=1)),
        xp_on(young, today),
    ])
    await db_session.commit()

    cohorts = {c["week_start"]: c for c in (await get(admin_headers))["cohorts"]}
    old_week = (signup - timedelta(days=signup.weekday())).isoformat()
    young_week = (today - timedelta(days=today.weekday())).isoformat()

    m = cohorts[old_week]
    assert m["size"] == 2
    assert m["d1"] == {"eligible": 2, "retained": 1, "rate": 50.0}
    assert m["d7"] == {"eligible": 2, "retained": 0, "rate": 0.0}
    assert m["d30"] == {"eligible": 2, "retained": 1, "rate": 50.0}

    y = cohorts[young_week]
    assert y["size"] == 1
    for h in ("d1", "d7", "d30"):
        assert y[h] == {"eligible": 0, "retained": 0, "rate": None}


async def _week_cohort(body: dict, signup) -> dict:
    week = (signup - timedelta(days=signup.weekday())).isoformat()
    return next(c for c in body["cohorts"] if c["week_start"] == week)


@pytest.mark.asyncio
async def test_test_role_accounts_are_not_signups(db_session, admin_headers):
    role = Role(name="Test", slug="test", level=0, description="t", is_system=True, is_active=True)
    db_session.add(role)
    await db_session.commit()
    db_session.add_all([make_user("tester", 10, role_id=role.id), make_user("human", 10)])
    await db_session.commit()
    assert step(await get(admin_headers), "signed_up")["count"] == 1


@pytest.mark.asyncio
async def test_achievement_xp_alone_is_not_a_return(db_session, admin_headers):
    today = datetime.now(timezone.utc).date()
    signup = today - timedelta(days=10)
    bystander, learner = make_user("bystander", 10), make_user("learner2", 10)
    db_session.add_all([bystander, learner])
    await db_session.commit()
    next_day = signup + timedelta(days=1)
    db_session.add_all([
        xp_on(bystander, next_day, source="achievement"),
        xp_on(bystander, next_day, source="achievement_batch"),
        DailyActivity(user_id=bystander.id, activity_date=next_day, xp_earned=10),
        xp_on(learner, next_day, source="lesson"),
    ])
    await db_session.commit()

    d1 = (await _week_cohort(await get(admin_headers), signup))["d1"]
    assert d1 == {"eligible": 2, "retained": 1, "rate": 50.0}


@pytest.mark.asyncio
async def test_a_failed_lesson_attempt_is_a_return(db_session, admin_headers, test_lesson):
    today = datetime.now(timezone.utc).date()
    signup = today - timedelta(days=10)
    learner = make_user("failer", 10)
    db_session.add(learner)
    await db_session.commit()
    started = datetime.combine(signup + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=23)
    db_session.add(LessonAttempt(user_id=learner.id, lesson_id=test_lesson.id, started_at=started, passed=False, score=0))
    await db_session.commit()

    d1 = (await _week_cohort(await get(admin_headers), signup))["d1"]
    assert d1 == {"eligible": 1, "retained": 1, "rate": 100.0}


@pytest.mark.asyncio
async def test_retention_totals_sum_the_cohorts(db_session, admin_headers):
    today = datetime.now(timezone.utc).date()
    a, b, c = make_user("ta", 40), make_user("tb", 20), make_user("tc", 20)
    db_session.add_all([a, b, c])
    await db_session.commit()
    db_session.add_all([
        xp_on(a, today - timedelta(days=39)),
        xp_on(b, today - timedelta(days=19)),
        xp_on(b, today - timedelta(days=13)),
    ])
    await db_session.commit()

    body = await get(admin_headers)
    assert len(body["cohorts"]) >= 2
    for h in ("d1", "d7", "d30"):
        eligible = sum(c_[h]["eligible"] for c_ in body["cohorts"])
        retained = sum(c_[h]["retained"] for c_ in body["cohorts"])
        assert body["retention_totals"][h] == {
            "eligible": eligible,
            "retained": retained,
            "rate": round(retained / eligible * 100, 1) if eligible else None,
        }
    assert body["retention_totals"]["d1"]["retained"] == 2
    assert body["retention_totals"]["d7"]["retained"] == 1
    assert body["retention_totals"]["d30"]["eligible"] == 1
