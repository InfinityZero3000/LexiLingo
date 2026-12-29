"""Each retention rule removes what is past its window and nothing else."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.table_growth import TABLE_GROWTH
from app.models.api_cache import APICacheEntry
from app.models.gamification import ActivityFeed
from app.models.games import GameSession
from app.models.learner_error import LearnerError
from app.models.mistake import MistakeNotebookEntry
from app.models.notification import Notification
from app.models.progress import LessonAttempt, LessonCompletion, QuestionAttempt
from app.models.rbac import AuditLog
from app.services import retention_service
from app.services.retention_service import RULES, RetentionReport, run_retention

NOW = datetime(2027, 6, 1, 4, 30, tzinfo=UTC)


def _ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


async def _left(db, model) -> int:
    return await db.scalar(select(func.count()).select_from(model))


def test_every_pruned_table_has_a_rule():
    tables = {rule.model.__tablename__ for rule in RULES}
    assert tables == {t for t, v in TABLE_GROWTH.items() if v == "pruned:prune-old-rows"}


async def test_counting_removes_nothing_and_applying_removes_the_same_rows(db_session, test_user, monkeypatch):
    uid = test_user.id
    db_session.add_all([
        *(LearnerError(user_id=uid, source="lesson", created_at=_ago(d)) for d in (89, 91, 200, 300)),
        ActivityFeed(user_id=uid, activity_type="x", message="m", created_at=_ago(91)),
        Notification(user_id=uid, type="t", title="t", body="b", is_read=True, created_at=_ago(91)),
        Notification(user_id=uid, type="t", title="t", body="b", is_read=False, created_at=_ago(91)),
        Notification(user_id=uid, type="t", title="t", body="b", is_read=False, created_at=_ago(181)),
    ])
    await db_session.commit()
    counted = await run_retention(db_session, NOW, apply=False)
    counted = counted.rows
    assert set(counted) == {rule.name for rule in RULES}
    assert (counted["learner_errors"], counted["activity_feeds"], counted["notifications"]) == (3, 1, 2)
    assert await _left(db_session, LearnerError) == 4

    assert (await run_retention(db_session, NOW, apply=True, batch=2)).rows == counted
    assert await _left(db_session, LearnerError) == 1
    assert await _left(db_session, Notification) == 1
    assert sum((await run_retention(db_session, NOW, apply=False)).rows.values()) == 0


async def test_a_finished_game_loses_its_state_and_keeps_its_row(db_session, test_user):
    def game(done, made):
        return GameSession(
            user_id=test_user.id, game_type="matching", session_data={"items": [1]},
            completed_at=None if done is None else _ago(done), created_at=_ago(made),
        )

    fresh, stale, old, open_new, open_old = game(29, 29), game(31, 31), game(401, 401), game(None, 13), game(None, 15)
    db_session.add_all([fresh, stale, old, open_new, open_old])
    await db_session.commit()
    ids = {"fresh": fresh.id, "stale": stale.id, "old": old.id, "open_new": open_new.id}
    await run_retention(db_session, NOW, apply=True)
    db_session.expire_all()
    rows = {r.id: r.session_data for r in (await db_session.scalars(select(GameSession))).all()}
    played = {"items": [1]}
    assert rows == {ids["fresh"]: played, ids["stale"]: None, ids["old"]: None, ids["open_new"]: played}


async def test_lesson_history_keeps_graded_answers_and_passes_recorded_nowhere_else(
    db_session, test_user, test_lesson
):
    def attempt(days, passed):
        return LessonAttempt(user_id=test_user.id, lesson_id=test_lesson.id, started_at=_ago(days), finished_at=_ago(days), passed=passed)

    ninety, failed, only_record = attempt(91, True), attempt(401, False), attempt(401, True)
    db_session.add_all([ninety, failed, only_record])
    await db_session.flush()
    db_session.add_all([
        QuestionAttempt(lesson_attempt_id=ninety.id, question_id="a", question_type="mc"),
        QuestionAttempt(lesson_attempt_id=ninety.id, question_id="b", question_type="writing",
                        productive_grade={"score": 1}, productive_graded_at=_ago(90)),
    ])
    await db_session.commit()
    await run_retention(db_session, NOW, apply=True)
    assert (await db_session.scalars(select(QuestionAttempt.question_id))).all() == ["b"]
    assert await _left(db_session, LessonAttempt) == 2

    db_session.add(LessonCompletion(user_id=test_user.id, lesson_id=test_lesson.id, is_passed=True, best_score=90))
    await db_session.commit()
    await run_retention(db_session, NOW, apply=True)
    assert await _left(db_session, LessonAttempt) == 1


async def test_the_notebook_keeps_the_newest_mistakes_of_each_learner(db_session, test_user, monkeypatch):
    monkeypatch.setattr(retention_service, "MISTAKES_KEPT_PER_LEARNER", 2)
    db_session.add_all([
        MistakeNotebookEntry(
            user_id=test_user.id, source_type="lesson", source_id=str(n), question=f"q{n}",
            question_hash=uuid.uuid4().hex, created_at=_ago(n), updated_at=_ago(n),
        )
        for n in range(4)
    ])
    await db_session.commit()
    await run_retention(db_session, NOW, apply=True)
    assert sorted((await db_session.scalars(select(MistakeNotebookEntry.question))).all()) == ["q0", "q1"]


async def test_one_broken_rule_does_not_stop_the_others(db_session, test_user, monkeypatch):
    db_session.add(LearnerError(user_id=test_user.id, source="lesson", created_at=_ago(100)))
    await db_session.commit()

    def broken(_now):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        retention_service, "RULES", (retention_service.Rule("bad", LearnerError, broken), *RULES)
    )
    result = await run_retention(db_session, NOW, apply=True)
    assert result.failed == ["bad"] and result.rows["learner_errors"] == 1


async def test_a_rule_that_would_empty_a_table_is_refused(db_session, test_user, monkeypatch):
    monkeypatch.setattr(retention_service, "MAX_ROWS_PER_RUN", 2)
    db_session.add_all([
        *(LearnerError(user_id=test_user.id, source="lesson", created_at=_ago(100)) for _ in range(3)),
        ActivityFeed(user_id=test_user.id, activity_type="x", message="m", created_at=_ago(91)),
    ])
    await db_session.commit()
    result = await run_retention(db_session, NOW, apply=True)
    assert result.refused == {"learner_errors": 3} and result.rows["activity_feeds"] == 1
    assert await _left(db_session, LearnerError) == 3
    db_session.add_all(LearnerError(user_id=test_user.id, source="lesson", created_at=_ago(1)) for _ in range(12))
    await db_session.commit()
    assert (await run_retention(db_session, NOW, apply=True)).rows["learner_errors"] == 3, "20% of a larger table"


async def test_cached_answers_outlive_their_longest_freshness(db_session):
    db_session.add_all([
        APICacheEntry(cache_key=f"{name}{days}", api_name=name, data="{}", created_at=_ago(days), updated_at=_ago(days))
        for name, days in (("youtube", 370), ("youtube", 401), ("books_quiz", 900))
    ])
    await db_session.commit()
    await run_retention(db_session, NOW, apply=True)
    assert set(await db_session.scalars(select(APICacheEntry.cache_key))) == {"youtube370", "books_quiz900"}


@pytest.mark.parametrize("enabled", [False, True])
async def test_the_nightly_task_deletes_only_when_switched_on(monkeypatch, enabled):
    from app.tasks import retention as task

    seen = {}

    async def fake(_db, _now, *, apply):
        seen["apply"] = apply
        return RetentionReport()

    monkeypatch.setattr(task, "run_retention", fake)
    monkeypatch.setattr(task.settings, "RETENTION_DELETE_ENABLED", enabled)
    assert (await task._prune_old_rows())["applied"] is enabled
    assert seen["apply"] is enabled


async def test_the_audit_log_is_kept_for_400_days(db_session):
    db_session.add_all(
        AuditLog(action=f"a{days}", resource_type="user", created_at=_ago(days)) for days in (1, 399, 401)
    )
    await db_session.commit()
    await run_retention(db_session, NOW, apply=True)
    assert set(await db_session.scalars(select(AuditLog.action))) == {"a1", "a399"}


@pytest.mark.parametrize("report", [RetentionReport(failed=["x"]), RetentionReport(refused={"x": 5000})])
async def test_an_incomplete_run_fails_the_task_so_somebody_hears_of_it(monkeypatch, report):
    from app.tasks import retention as task

    async def fake(_db, _now, *, apply):
        return report

    monkeypatch.setattr(task, "run_retention", fake)
    with pytest.raises(task.RetentionIncomplete, match="x"):
        await task._prune_old_rows()
