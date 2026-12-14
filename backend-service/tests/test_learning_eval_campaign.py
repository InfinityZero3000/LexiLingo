"""Campaign boundaries and real PostgreSQL study-cohort collection regressions."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings, settings
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.proficiency import ExerciseAttempt, SkillType
from app.models.rbac import Role
from app.models.user import User
from app.services.learning_eval_campaign import enrollment_open, is_real_account
from app.services.learning_eval_report import load_study
from app.services.learning_eval_service import StudyRefusal, consent, start, status
from app.services.learning_eval_study import CONSENT_VERSION, ITEM_BANK_VERSION
from scripts import learning_eval_campaign as campaign_cli
from scripts.seed_learning_eval_exams import seed_learning_eval_exams

START = datetime(2026, 12, 14, tzinfo=UTC)
END = START + timedelta(days=7)


@pytest.fixture
def campaign(monkeypatch):
    monkeypatch.setattr(settings, "LEARNING_EVAL_CAMPAIGN_ID", "production-study-test")
    monkeypatch.setattr(settings, "LEARNING_EVAL_ENROLLMENT_OPENS_AT", START)
    monkeypatch.setattr(settings, "LEARNING_EVAL_ENROLLMENT_CLOSES_AT", END)


@pytest.mark.parametrize("overrides", [
    {"LEARNING_EVAL_ENROLLMENT_OPENS_AT": START},
    {"LEARNING_EVAL_ENROLLMENT_CLOSES_AT": END},
    {"LEARNING_EVAL_ENROLLMENT_OPENS_AT": START, "LEARNING_EVAL_ENROLLMENT_CLOSES_AT": START},
    {"LEARNING_EVAL_ENROLLMENT_OPENS_AT": END, "LEARNING_EVAL_ENROLLMENT_CLOSES_AT": START},
    {"LEARNING_EVAL_ENROLLMENT_OPENS_AT": START.replace(tzinfo=None), "LEARNING_EVAL_ENROLLMENT_CLOSES_AT": END},
    {"LEARNING_EVAL_CAMPAIGN_ID": " ", "LEARNING_EVAL_ENROLLMENT_OPENS_AT": START, "LEARNING_EVAL_ENROLLMENT_CLOSES_AT": END},
])
def test_settings_refuse_ambiguous_campaigns(overrides):
    values = {
        "DATABASE_URL": "postgresql+asyncpg://localhost/lexilingo_test",
        "SECRET_KEY": "test-secret-only",
        "APP_ENV": "testing",
        "ALLOWED_HOSTS": ["localhost"],
        "LEARNING_EVAL_CAMPAIGN_ID": "study",
        "LEARNING_EVAL_ENROLLMENT_OPENS_AT": None,
        "LEARNING_EVAL_ENROLLMENT_CLOSES_AT": None,
    }
    values.update(overrides)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


@pytest.mark.parametrize(("offset", "accepting"), [
    (timedelta(microseconds=-1), False),
    (timedelta(), True),
    (timedelta(days=7, microseconds=-1), True),
    (timedelta(days=7), False),
])
def test_recruitment_is_start_inclusive_end_exclusive(campaign, offset, accepting):
    assert enrollment_open(START + offset) is accepting


def test_production_never_opens_recruitment_without_dates(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "LEARNING_EVAL_ENROLLMENT_OPENS_AT", None)
    monkeypatch.setattr(settings, "LEARNING_EVAL_ENROLLMENT_CLOSES_AT", None)
    assert enrollment_open(START) is False


@pytest.mark.parametrize(("email", "role", "active", "expected"), [
    ("learner@example.com", "user", True, True),
    ("learner@example.com", "test", True, False),
    ("learner@example.com", "admin", True, False),
    ("learner@example.com", "super_admin", True, False),
    ("learner@example.com", "user", False, False),
    ("PERF-LOAD-123@example.com", "user", True, False),
    ("loadtest-123@example.com", "user", True, False),
    ("person@loadtest.invalid", "user", True, False),
    ("person@loadtest.local", "user", True, False),
])
def test_synthetic_or_inactive_accounts_are_not_real_learners(email, role, active, expected):
    user = SimpleNamespace(email=email, role_slug=role, is_active=active)
    assert is_real_account(user) is expected


async def test_closed_recruitment_refuses_consent_without_creating_a_record(db_session, test_user, campaign):
    await seed_learning_eval_exams(db_session)
    with pytest.raises(StudyRefusal) as exc:
        await consent(db_session, test_user, CONSENT_VERSION, END)
    assert exc.value.reason == "recruitment_closed"
    assert await db_session.scalar(select(func.count()).select_from(LearningEvalEnrollment)) == 0
    payload = await status(db_session, test_user, END)
    assert payload["phase"] == "unavailable"
    assert payload["campaign"]["enrollment_open"] is False


@pytest.mark.parametrize("kind", ["test_role", "staff_role", "perf_email"])
async def test_ineligible_accounts_cannot_consent_even_during_recruitment(db_session, test_user, campaign, kind):
    if kind in {"test_role", "staff_role"}:
        role = Role(name="Excluded", slug="test" if kind == "test_role" else "admin", level=0)
        db_session.add(role)
        test_user.role = role
    else:
        test_user.email = "perf-load-123@loadtest.invalid"
    await db_session.commit()
    with pytest.raises(StudyRefusal) as exc:
        await consent(db_session, test_user, CONSENT_VERSION, START)
    assert exc.value.reason == "ineligible"
    assert await db_session.scalar(select(func.count()).select_from(LearningEvalEnrollment)) == 0


async def test_in_progress_pre_resumes_after_close_but_new_pre_cannot_start(db_session, test_user, campaign):
    await seed_learning_eval_exams(db_session)
    await consent(db_session, test_user, CONSENT_VERSION, END - timedelta(minutes=2))
    await db_session.commit()
    attempt = await start(db_session, test_user, "pre", END - timedelta(minutes=1))
    await db_session.commit()
    resumed = await start(db_session, test_user, "pre", END + timedelta(minutes=1))
    assert resumed.id == attempt.id


async def test_consent_without_pre_cannot_start_after_close(db_session, test_user, campaign):
    await seed_learning_eval_exams(db_session)
    await consent(db_session, test_user, CONSENT_VERSION, END - timedelta(minutes=2))
    await db_session.commit()
    with pytest.raises(StudyRefusal) as exc:
        await start(db_session, test_user, "pre", END)
    assert exc.value.reason == "recruitment_closed"


async def _participant(db, name, consented, *, pre_submitted=None, role=None, email=None):
    user = User(email=email or f"{name}@example.com", username=name, hashed_password="not-an-auth-test", is_active=True)
    if role is not None:
        user.role = role
    db.add(user)
    await db.flush()
    enrollment = LearningEvalEnrollment(
        user_id=user.id, consent_version=CONSENT_VERSION, consented_at=consented,
        item_bank_version=ITEM_BANK_VERSION, status="pre_done" if pre_submitted else "consented",
        assigned_at=pre_submitted,
        assignment={"one": "practice", "two": "control"} if pre_submitted else None,
        assignment_inputs={"one": {"skill": "grammar", "pre_score": 0}, "two": {"skill": "grammar", "pre_score": 0}} if pre_submitted else None,
    )
    db.add(enrollment)
    if pre_submitted:
        db.add(LearningEvalAttempt(
            user_id=user.id, form="pre", question_ids=[], form_hash="0" * 64,
            items_snapshot=[], answers={}, item_scores={}, score_pct=0,
            started_at=pre_submitted - timedelta(minutes=5), expires_at=pre_submitted + timedelta(minutes=40),
            submitted_at=pre_submitted, status="submitted",
        ))
    await db.flush()
    return user


async def test_enrolled_learner_can_start_post_after_recruitment_closes(db_session, campaign):
    await seed_learning_eval_exams(db_session)
    pre_time = END - timedelta(minutes=1)
    user = await _participant(db_session, "followup", pre_time, pre_submitted=pre_time)
    await db_session.commit()
    post = await start(db_session, user, "post", pre_time + timedelta(days=7))
    assert post.form == "post"
    assert len(post.items_snapshot) == 30
    assert (await status(db_session, user, pre_time + timedelta(days=7)))["phase"] == "post"


async def test_report_uses_consent_window_and_excludes_test_and_perf_accounts(db_session):
    role = Role(name="Synthetic", slug="test", level=0)
    db_session.add(role)
    await _participant(db_session, "before", START - timedelta(microseconds=1))
    await _participant(db_session, "included_start", START)
    await _participant(db_session, "included_last", END - timedelta(microseconds=1))
    await _participant(db_session, "excluded_end", END)
    await _participant(db_session, "synthetic", START, role=role)
    await _participant(db_session, "perf", START, email="perf-load-55@loadtest.invalid")
    await db_session.commit()
    learners, flow = await load_study(db_session, END, campaign_start=START, campaign_end=END)
    assert learners == []
    assert flow["consented"] == 2
    assert flow["excluded_test_accounts"] == 2
    assert flow["phase_pre"] == 2


async def test_snapshot_counts_unique_participant_days_and_does_not_invent_outcomes(db_session, db_engine, monkeypatch, campaign):
    await seed_learning_eval_exams(db_session)
    # A recent participant has reached day 0 only; no denominator should include
    # that learner for day 1 even when another learner has reached it.
    now = datetime.now(UTC)
    begin, end = now - timedelta(days=4), now + timedelta(days=3)
    established = await _participant(db_session, "established", begin, pre_submitted=now - timedelta(days=2))
    await _participant(db_session, "recent", now - timedelta(hours=1), pre_submitted=now - timedelta(hours=1))
    outsider = await _participant(db_session, "outsider", begin - timedelta(seconds=1), pre_submitted=now - timedelta(days=2))
    for user, when, kind in [
        (established, now - timedelta(days=2) + timedelta(minutes=5), "learning_eval_practice"),
        (established, now - timedelta(days=2) + timedelta(minutes=6), "learning_eval_practice"),
        (established, now - timedelta(days=1) + timedelta(minutes=5), "learning_eval_practice"),
        (established, now - timedelta(hours=1), "grammar_choice"),
        (outsider, now - timedelta(days=1), "learning_eval_practice"),
    ]:
        db_session.add(ExerciseAttempt(
            user_id=user.id, exercise_type=kind, skill=SkillType.GRAMMAR,
            difficulty_level="A1", is_correct=True, score=100, attempted_at=when,
        ))
    await db_session.commit()
    # Swap in a genuine test-engine session factory, never a mocked session.
    monkeypatch.setattr(campaign_cli, "AsyncSessionLocal", async_sessionmaker(db_engine, expire_on_commit=False))
    report = await campaign_cli.snapshot(begin, end)
    assert report["data_source"] == "nonproduction_observed"
    assert report["readiness"] == "ready"
    assert report["analysis_status"] == "insufficient_outcomes"
    assert report["analysis_stage"] == "provisional"
    assert report["flow"]["randomised"] == 2
    assert report["practice_retention"][0] == {
        "day_since_pre": 0, "participants_practiced": 1, "participants_reached_day": 2,
    }
    assert report["practice_retention"][1] == {
        "day_since_pre": 1, "participants_practiced": 1, "participants_reached_day": 1,
    }
    assert "analysis" not in report and "rows" not in report


async def test_missing_papers_are_a_readiness_failure_not_a_zero_effect(db_session, db_engine, monkeypatch):
    monkeypatch.setattr(campaign_cli, "AsyncSessionLocal", async_sessionmaker(db_engine, expire_on_commit=False))
    report = await campaign_cli.snapshot(START, END)
    assert report["papers_ready"] is False
    assert report["readiness"] == "blocked_missing_papers"
    assert report["analysis_status"] == "insufficient_outcomes"


@pytest.mark.parametrize("value", ["2026-12-14", "2026-12-14T10:30:00"])
def test_cli_rejects_timestamps_without_timezone(value):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        campaign_cli.timestamp(value)


def test_cli_normalizes_campaign_dates_to_utc():
    assert campaign_cli.timestamp("2026-12-14T07:00:00+07:00") == START


async def test_historical_report_excludes_post_and_consent_after_cutoff(db_session, db_engine, monkeypatch):
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=2)
    begin, end = now - timedelta(days=10), now - timedelta(days=3)
    user = await _participant(db_session, "historical", begin, pre_submitted=now - timedelta(days=9))
    await _participant(db_session, "future_consent", cutoff + timedelta(hours=1))
    post_time = cutoff + timedelta(hours=1)
    db_session.add(LearningEvalAttempt(
        user_id=user.id, form="post", question_ids=["one"], form_hash="1" * 64,
        items_snapshot=[{
            "id": "one", "prompt": "Past tense", "type": "multiple_choice", "options": ["went"],
            "answer": {"correct": "went"}, "explanation": "Past", "concept_id": "one", "skill": "grammar",
        }],
        answers={"one": "went"}, item_scores={"one": 1}, score_pct=100,
        started_at=post_time - timedelta(minutes=5), expires_at=post_time + timedelta(minutes=40),
        submitted_at=post_time, status="submitted", days_since_pre=7, late=False,
    ))
    await db_session.commit()
    learners, flow = await load_study(db_session, cutoff)
    assert learners == []
    assert flow["consented"] == 1
    assert flow["randomised"] == 1
    assert flow["no_post_outcome"] == 1
    learners_now, flow_now = await load_study(db_session, now)
    assert len(learners_now) == 1
    assert flow_now["consented"] == 2
    monkeypatch.setattr(campaign_cli, "AsyncSessionLocal", async_sessionmaker(db_engine, expire_on_commit=False))
    historical = await campaign_cli.snapshot(begin, end, as_of=cutoff)
    assert historical["as_of"] == cutoff.isoformat()
    assert historical["analysis_status"] == "insufficient_outcomes"
    assert historical["flow"]["no_post_outcome"] == 1


async def test_disabled_study_reminders_do_not_query_or_send(monkeypatch):
    from app.services.learning_eval_reminders import run_post_reminders

    monkeypatch.setattr(settings, "LEARNING_EVAL_REMINDERS_ENABLED", False)

    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError(f"Disabled reminders accessed {name}")

    result = await run_post_reminders(Forbidden(), datetime.now(UTC), push=Forbidden())
    assert result["disabled"] == 1
    assert result["selected"] == result["inbox"] == result["pushed"] == 0
