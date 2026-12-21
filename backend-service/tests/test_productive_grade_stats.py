"""Shadow grading monitor: rollup, health report, alerts, retention and the admin read-outs."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.progress import LessonAttempt, ProductiveGradeDailyStat, QuestionAttempt
from app.services import productive_grade_stats as stats

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def _row(outcome="graded", n=1, passed=0, score=0.0, latency=0, skill="writing", cefr="B1", day=None):
    return ProductiveGradeDailyStat(
        day=day or NOW.date(), skill=skill, cefr=cefr, outcome=outcome,
        n=n, passed=passed, score_sum=score, latency_ms_sum=latency,
    )


def test_outcome_of_maps_grades_to_a_bounded_vocabulary():
    assert stats.outcome_of({"score": 80.0, "pass": True}) == ("graded", True, 80.0)
    assert stats.outcome_of({"abstain": True, "abstain_reason": "stuffing", "score": 0}) == ("stuffing", False, 0.0)
    assert stats.outcome_of({"abstain": True, "abstain_reason": "something new"})[0] == "other"
    assert stats.outcome_of({"score": float("nan")})[0] == "invalid_score"
    assert stats.outcome_of({"score": True})[0] == "invalid_score"


def test_skill_of_grade_prefers_the_stored_skill_then_the_rubric():
    assert stats.skill_of_grade({"skill": "speaking"}) == "speaking"
    assert stats.skill_of_grade({"rubric_version": "read-aloud-wer-v1"}) == "speaking"
    assert stats.skill_of_grade({"abstain": True}) == "writing"


def test_aggregate_excludes_skips_and_reports_rates_and_reasons():
    agg = stats.aggregate(
        [
            _row(n=6, passed=4, score=420.0, latency=60_000),
            _row("stuffing", n=2, latency=20_000),
            _row("grader_unreachable", n=2),
            _row("skipped_cap", n=50),
            _row("skipped_level", n=3),
        ]
    )
    assert (agg["n"], agg["graded"], agg["abstained"]) == (10, 6, 4)
    assert agg["skipped"] == {"skipped_cap": 50, "skipped_level": 3}
    assert agg["abstain_rate"] == 0.4 and agg["unreachable_rate"] == 0.2
    assert agg["abstain_reasons"] == {"stuffing": 2, "grader_unreachable": 2}
    assert agg["pass_rate"] == pytest.approx(4 / 6) and agg["mean_score"] == 70.0
    assert agg["mean_latency_ms"] == 8_000


def test_an_empty_window_has_no_rates_and_no_alerts():
    agg = stats.aggregate([])
    assert agg["n"] == 0 and agg["abstain_rate"] is None and agg["abstain_ci"] is None
    assert stats.detect_alerts(agg) == []


def test_alerts_need_enough_gradings_and_fire_on_each_threshold():
    quiet = stats.aggregate([_row("grader_unreachable", n=stats.ALERT_MIN_N - 1)])
    assert stats.detect_alerts(quiet) == []

    unreachable = stats.aggregate([_row(n=60), _row("grader_unreachable", n=20)])
    assert [a.kind for a in stats.detect_alerts(unreachable)] == ["unreachable"]

    abstaining = stats.aggregate([_row(n=20), _row("low_stt_conf", n=60)])
    assert [a.kind for a in stats.detect_alerts(abstaining)] == ["abstain"]

    slow = stats.aggregate([_row(n=30, latency=30 * 25_000)])
    assert [a.kind for a in stats.detect_alerts(slow)] == ["latency"]

    healthy = stats.aggregate([_row(n=60, latency=60 * 3_000), _row("stuffing", n=5)])
    assert stats.detect_alerts(healthy) == []


def test_abstain_alert_uses_the_lower_bound_not_the_point_estimate():
    barely = stats.aggregate([_row(n=12), _row("stuffing", n=8)])
    assert barely["abstain_rate"] == 0.4 and stats.detect_alerts(barely) == []


def test_alert_mail_escapes_markup():
    subject, text, page = stats.render_alert([stats.Alert("x", "rate <b>high</b>")])
    assert "1 alert" in subject and "<b>" not in page and "&lt;b&gt;" in page and "rate <b>high</b>" in text


@pytest.mark.asyncio
async def test_record_grade_adds_up_in_one_row_per_day_skill_level_outcome(db_session):
    for score in (80.0, 40.0):
        await stats.record_grade(
            db_session, skill="writing", cefr="B1", grade={"score": score, "pass": score >= 70}, latency_ms=2_000, now=NOW
        )
    await stats.record_grade(
        db_session, skill="writing", cefr="B1", grade={"abstain": True, "abstain_reason": "stuffing"}, latency_ms=500, now=NOW
    )
    await db_session.commit()
    rows = {r.outcome: r for r in (await db_session.execute(select(ProductiveGradeDailyStat))).scalars()}
    assert set(rows) == {"graded", "stuffing"}
    graded = rows["graded"]
    assert (graded.n, graded.passed, graded.score_sum, graded.latency_ms_sum) == (2, 1, 120.0, 4_000)
    assert rows["stuffing"].n == 1


@pytest.mark.asyncio
async def test_daily_cap_counts_gradings_but_not_skips(db_session):
    with patch.object(stats.settings, "LESSON_PRODUCTIVE_GRADING_DAILY_CAP", 3):
        for _ in range(2):
            await stats.record_grade(db_session, skill="writing", cefr="A1", grade={"score": 50.0}, latency_ms=1, now=NOW)
        await stats.record_skip(db_session, skill="writing", cefr="A1", now=NOW)
        await db_session.commit()
        assert await stats.daily_cap_reached(db_session, NOW) is False
        await stats.record_grade(db_session, skill="speaking", cefr="B2", grade={"score": 50.0}, latency_ms=1, now=NOW)
        await db_session.commit()
        assert await stats.daily_cap_reached(db_session, NOW) is True
        assert await stats.daily_cap_reached(db_session, NOW + timedelta(days=1)) is False
    with patch.object(stats.settings, "LESSON_PRODUCTIVE_GRADING_DAILY_CAP", 0):
        assert await stats.daily_cap_reached(db_session, NOW) is False


@pytest.mark.asyncio
async def test_health_report_windows_series_and_cells(db_session):
    old = NOW - timedelta(days=10)
    await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"score": 90.0, "pass": True}, latency_ms=1000, now=NOW)
    await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"score": 30.0, "pass": False}, latency_ms=1000, now=old)
    await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"score": 30.0}, latency_ms=1000, now=NOW - timedelta(days=45))
    await db_session.commit()
    report = await stats.health_report(db_session, NOW)
    assert report["windows"]["1d"]["graded"] == 1
    assert report["windows"]["7d"]["graded"] == 1
    assert report["windows"]["30d"]["graded"] == 2
    assert [p["day"] for p in report["series"]] == [old.date().isoformat(), NOW.date().isoformat()]
    cell = report["by_skill_cefr"][0]
    assert (cell["skill"], cell["cefr"], cell["n"], cell["mean_score"]) == ("writing", "B1", 2, 60.0)
    assert report["last_graded_day"] == NOW.date().isoformat()
    assert report["thresholds"]["daily_cap"] == stats.settings.LESSON_PRODUCTIVE_GRADING_DAILY_CAP


@pytest.mark.asyncio
async def test_health_check_mails_once_per_cooldown_and_never_when_off(db_session):
    await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"score": 80.0, "pass": True}, latency_ms=100, now=NOW)
    for _ in range(25):
        await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"abstain": True, "abstain_reason": "grader_unreachable"}, latency_ms=100, now=NOW)
    await db_session.commit()

    class _Redis:
        def __init__(self):
            self.keys = set()

        async def set(self, key, value, nx=False, ex=None):
            if nx and key in self.keys:
                return None
            self.keys.add(key)
            return True

    redis = _Redis()
    with patch.object(stats.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "shadow"), patch.object(
        stats.ops_errors, "send_report", autospec=True, return_value=["ops@example.com"]
    ) as send:
        first = await stats.run_health_check(db_session, redis, NOW)
        second = await stats.run_health_check(db_session, redis, NOW)
    assert first["mailed"] == 1 and "unreachable" in first["alerts"]
    assert second["mailed"] == 0 and second["alerts"] == first["alerts"]
    assert send.await_count == 1

    with patch.object(stats.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "off"):
        assert await stats.run_health_check(db_session, redis, NOW) == {"skipped": "mode off"}


async def _attempt_with_grade(db, user, lesson, graded_at, grade):
    attempt = LessonAttempt(
        user_id=user.id, lesson_id=lesson.id, started_at=graded_at, finished_at=graded_at, total_questions=1,
        lives_remaining=3, hints_used=0, passed=False, score=0, xp_earned=0,
    )
    db.add(attempt)
    await db.flush()
    qa = QuestionAttempt(
        lesson_attempt_id=attempt.id, question_id=str(uuid4()), question_type="short_writing_answer",
        user_answer="secret answer text", productive_grade=grade, productive_graded_at=graded_at,
    )
    db.add(qa)
    await db.flush()
    return qa


@pytest.mark.asyncio
async def test_prune_clears_old_grades_in_batches_and_keeps_the_rollup(db_session, test_user, test_lesson):
    old = await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(days=200), {"score": 50.0})
    old_too = await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(days=400), {"score": 60.0})
    fresh = await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(days=10), {"score": 70.0})
    await stats.record_grade(db_session, skill="writing", cefr="B1", grade={"score": 50.0}, latency_ms=1, now=NOW - timedelta(days=200))
    await db_session.commit()

    with patch.object(stats, "PRUNE_BATCH", 1):
        cleared = await stats.prune_raw_grades(db_session, NOW)
    assert cleared == 2
    await db_session.refresh(old)
    await db_session.refresh(old_too)
    await db_session.refresh(fresh)
    assert old.productive_grade is None and old.productive_graded_at is None
    assert old_too.productive_grade is None
    assert fresh.productive_grade == {"score": 70.0}
    assert old.user_answer == "secret answer text"
    assert await db_session.scalar(select(func.count()).select_from(ProductiveGradeDailyStat)) == 1
    assert await stats.prune_raw_grades(db_session, NOW) == 0


@pytest.mark.asyncio
async def test_user_summary_has_scores_but_never_the_answer(db_session, test_user, test_lesson):
    await _attempt_with_grade(db_session, test_user, test_lesson, NOW, {"score": 80.0, "pass": True, "skill": "writing"})
    await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(hours=1), {"score": 40.0, "pass": False, "skill": "writing"})
    await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(hours=2), {"abstain": True, "abstain_reason": "stuffing", "skill": "writing"})
    await _attempt_with_grade(db_session, test_user, test_lesson, NOW - timedelta(hours=3), {"score": 90.0, "pass": True, "skill": "speaking"})
    await db_session.commit()
    summary = await stats.user_grading_summary(db_session, test_user.id)
    writing = next(s for s in summary["skills"] if s["skill"] == "writing")
    assert (writing["graded"], writing["abstained"], writing["mean_score"], writing["pass_rate"]) == (2, 1, 60.0, 0.5)
    assert summary["retention_days"] == stats.RAW_RETENTION_DAYS
    assert len(summary["recent"]) == 4 and "secret answer text" not in str(summary)
    assert summary["recent"][0]["score"] == 80.0
    other = await stats.user_grading_summary(db_session, uuid4())
    assert other["skills"] == [] and other["recent"] == []


@pytest.mark.asyncio
async def test_window_coverage_keeps_the_analytics_keys(db_session, test_user, test_lesson):
    await stats.record_grade(db_session, skill="writing", cefr="A2", grade={"score": 80.0, "pass": True}, latency_ms=1, now=NOW)
    await stats.record_grade(db_session, skill="writing", cefr="A2", grade={"abstain": True, "abstain_reason": "stuffing"}, latency_ms=1, now=NOW)
    await _attempt_with_grade(db_session, test_user, test_lesson, NOW, {"score": 80.0})
    await db_session.commit()
    report = await stats.window_coverage(db_session, NOW - timedelta(days=1), NOW + timedelta(days=1))
    assert {"n", "graded", "abstained", "abstain_rate", "abstain_ci", "abstain_reasons", "by_skill_cefr", "learners"} <= set(report)
    assert (report["n"], report["graded"], report["learners"]) == (2, 1, 1)
    assert report["abstain_reasons"] == {"stuffing": 1}


@pytest.mark.asyncio
async def test_admin_read_outs_need_permission(async_client, auth_headers, super_admin_headers, test_user):
    assert (await async_client.get("/api/v1/admin/ops/productive-grading", headers=auth_headers)).status_code == 403
    ok = await async_client.get("/api/v1/admin/ops/productive-grading", headers=super_admin_headers)
    assert ok.status_code == 200 and {"windows", "series", "thresholds", "mode"} <= set(ok.json())

    url = f"/api/v1/admin/users/{test_user.id}/productive-grading"
    assert (await async_client.get(url, headers=auth_headers)).status_code == 403
    mine = await async_client.get(url, headers=super_admin_headers)
    assert mine.status_code == 200 and mine.json()["data"]["skills"] == []
    missing = await async_client.get(f"/api/v1/admin/users/{uuid4()}/productive-grading", headers=super_admin_headers)
    assert missing.status_code == 404


def test_every_task_this_adds_is_scheduled():
    from app.core.celery_app import celery_app

    scheduled = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert {
        "app.tasks.productive_grading.prune_productive_grades",
        "app.tasks.productive_grading.check_productive_grading_health",
    } <= scheduled

