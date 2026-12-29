"""Row retention for the tables that grow with every learner action.

One rule per table: which rows are past their window and whether they are deleted or slimmed.
The reasons, readers and what survives are in docs/operations/DATA_RETENTION.md. With
RETENTION_DELETE_ENABLED off the task only counts. A rule that suddenly covers far more than a
night's worth of rows is refused: a wrong window must not empty a table before somebody looks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, func, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_cache import APICacheEntry
from app.models.content_quiz import ContentQuizAttempt
from app.models.gamification import ActivityFeed
from app.models.games import GameSession
from app.models.learner_error import LearnerError
from app.models.ai_answer_report import AiAnswerReport
from app.models.mistake import MistakeNotebookEntry
from app.models.notification import Notification
from app.models.progress import LessonAttempt, LessonCompletion, QuestionAttempt
from app.models.rbac import AuditLog
from app.models.reminder import ReminderDelivery
from app.models.vocabulary import VocabularyReview

logger = logging.getLogger(__name__)

BATCH_ROWS = 2000
# An open lesson is resumed for this long (routes/learning.py); later it starts again. Its answers
# must outlive it, so they are pruned by the attempt's start and only well after this.
RESUME_ATTEMPT_WITHIN = timedelta(days=30)
MISTAKES_KEPT_PER_LEARNER = 1000
# A rule may remove this many rows, or this share of its table if that is more.
MAX_ROWS_PER_RUN = 1000
MAX_SHARE_PER_RUN = 0.2


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    model: Any
    past_window: Callable[[datetime], ColumnElement[bool]]
    # Columns to overwrite instead of deleting the row.
    slim: dict[str, Any] | None = None


@dataclass(slots=True)
class RetentionReport:
    rows: dict[str, int] = field(default_factory=dict)
    refused: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)


def _older(column: Any, days: int) -> Callable[[datetime], ColumnElement[bool]]:
    return lambda now: column < now - timedelta(days=days)


def _old_answers(now: datetime) -> ColumnElement[bool]:
    old = select(LessonAttempt.id).where(LessonAttempt.started_at < now - timedelta(days=90))
    # A graded writing/speaking answer waits for prune_productive_grades (180 days): it is still being rated.
    return and_(QuestionAttempt.lesson_attempt_id.in_(old), QuestionAttempt.productive_graded_at.is_(None))


def _old_attempts(now: datetime) -> ColumnElement[bool]:
    recorded = exists().where(
        LessonCompletion.user_id == LessonAttempt.user_id,
        LessonCompletion.lesson_id == LessonAttempt.lesson_id,
        LessonCompletion.is_passed.is_(True),
    )
    # 400 days: the activation funnel looks back 365. A pass recorded nowhere else is kept.
    return and_(
        LessonAttempt.started_at < now - timedelta(days=400), or_(LessonAttempt.passed.is_not(True), recorded)
    )


def _old_notifications(now: datetime) -> ColumnElement[bool]:
    read, unread = now - timedelta(days=90), now - timedelta(days=180)
    return and_(
        Notification.created_at < read, or_(Notification.is_read.is_(True), Notification.created_at < unread)
    )


def _beyond_newest_mistakes(_now: datetime) -> ColumnElement[bool]:
    rank = func.row_number().over(
        partition_by=MistakeNotebookEntry.user_id,
        order_by=(MistakeNotebookEntry.updated_at.desc(), MistakeNotebookEntry.id),
    )
    ranked = select(MistakeNotebookEntry.id, rank.label("rank")).subquery()
    return MistakeNotebookEntry.id.in_(select(ranked.c.id).where(ranked.c.rank > MISTAKES_KEPT_PER_LEARNER))


RULES: tuple[Rule, ...] = (
    Rule("learner_errors", LearnerError, _older(LearnerError.created_at, 90)),
    Rule("question_attempts", QuestionAttempt, _old_answers),
    Rule("lesson_attempts", LessonAttempt, _old_attempts),
    Rule("vocabulary_reviews", VocabularyReview, _older(VocabularyReview.reviewed_at, 180)),
    Rule(
        "game_sessions_abandoned",
        GameSession,
        lambda now: and_(GameSession.completed_at.is_(None), GameSession.created_at < now - timedelta(days=14)),
    ),
    Rule(
        "game_sessions_state",
        GameSession,
        lambda now: and_(
            GameSession.completed_at < now - timedelta(days=30), GameSession.session_data.is_not(None)
        ),
        slim={"session_data": null()},
    ),
    # The finished row itself stays: it is small, and `games_completed` counts all of them.
    Rule("notifications", Notification, _old_notifications),
    Rule("activity_feeds", ActivityFeed, _older(ActivityFeed.created_at, 90)),
    Rule("content_quiz_attempts", ContentQuizAttempt, _older(ContentQuizAttempt.created_at, 180)),
    Rule("reminder_deliveries", ReminderDelivery, _older(ReminderDelivery.scheduled_for, 90)),
    Rule("mistake_notebook_entries", MistakeNotebookEntry, _beyond_newest_mistakes),
    Rule("ai_answer_reports", AiAnswerReport, _older(AiAnswerReport.created_at, 180)),
    # They hold IP addresses and emails and outlive the account; the owner chose 400 days.
    Rule("audit_logs", AuditLog, _older(AuditLog.created_at, 400)),
    # Captions and news quizzes are declared fresh for a year; a book quiz is generated once and kept.
    Rule(
        "api_cache_entries",
        APICacheEntry,
        lambda now: and_(
            APICacheEntry.updated_at < now - timedelta(days=400), APICacheEntry.api_name != "books_quiz"
        ),
    ),
)


async def _apply(db: AsyncSession, rule: Rule, now: datetime, batch: int) -> int:
    key = rule.model.id
    done = 0
    while ids := (await db.scalars(select(key).where(rule.past_window(now)).limit(batch))).all():
        statement = (
            delete(rule.model) if rule.slim is None else update(rule.model).values(rule.slim)
        ).where(key.in_(ids))
        result = await db.execute(statement.execution_options(synchronize_session=False))
        await db.commit()
        done += result.rowcount or 0
    return done


async def run_retention(
    db: AsyncSession, now: datetime, *, apply: bool, batch: int = BATCH_ROWS
) -> RetentionReport:
    """Rows past their window per rule: removed when ``apply``, otherwise only counted.

    A rule that fails or is refused is reported and the rest still run."""
    report = RetentionReport()
    for rule in RULES:
        try:
            table = select(func.count()).select_from(rule.model)
            due = int(await db.scalar(table.where(rule.past_window(now))) or 0)
            if due > max(MAX_ROWS_PER_RUN, MAX_SHARE_PER_RUN * int(await db.scalar(table) or 0)):
                report.refused[rule.name] = due
            else:
                report.rows[rule.name] = await _apply(db, rule, now, batch) if apply else due
        except Exception:
            await db.rollback()
            logger.exception("Retention rule %s failed", rule.name)
            report.failed.append(rule.name)
    return report
