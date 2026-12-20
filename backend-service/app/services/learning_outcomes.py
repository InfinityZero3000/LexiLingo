"""North-star learning outcome: delayed retention on objectively graded reviews."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.real_users import real_user_clause
from app.models.learner_state import LearnerObservationEvent as Event
from app.models.rbac import Role
from app.models.user import User
from app.services.learning_effectiveness_eval import (
    NON_LEARNING_PREFIXES,
    OBJECTIVE_SOURCES,
    ObservationTrace,
    delayed_retention,
    error_recurrence_by_attempt,
    weekly_delayed_retention,
)
from app.services.productive_grade_eval import productive_grading_report


def _population():
    test_users = select(User.id).join(Role, User.role_id == Role.id).where(Role.slug == "test")
    return (real_user_clause(), Event.user_id.not_in(test_users))


async def load_outcome_traces(db: AsyncSession, until: datetime) -> list[ObservationTrace]:
    """Every observation before ``until``: a review's gap needs the observation before the window."""
    rows = (
        await db.execute(
            select(
                Event.user_id, Event.concept_id, Event.outcome, Event.confidence,
                Event.observed_at, Event.question_format, Event.source,
            )
            .join(User, User.id == Event.user_id)
            .where(Event.outcome.in_(("correct", "incorrect")), Event.observed_at < until, *_population())
        )
    ).all()
    return [
        ObservationTrace(str(uid), concept, outcome, float(conf), at, fmt, source)
        for uid, concept, outcome, conf, at, fmt, source in rows
    ]


async def learning_outcomes_report(
    db: AsyncSession, since: datetime, until: datetime
) -> dict[str, Any]:
    # ponytail: loads every observation before `until` (bounded by the 365-day cleanup); add a snapshot table when volume makes this slow.
    traces = await load_outcome_traces(db, until)
    in_window = [t for t in traces if t.observed_at >= since]
    objective = [
        t for t in traces
        if t.source in OBJECTIVE_SOURCES and not t.concept_id.startswith(NON_LEARNING_PREFIXES)
    ]
    retention = delayed_retention(traces, since=since)
    source_since = await db.scalar(
        select(func.min(Event.observed_at))
        .join(User, User.id == Event.user_id)
        .where(Event.source.is_not(None), *_population())
    )
    return {
        "window": {"since": since.isoformat(), "until": until.isoformat()},
        "learners": retention.learners,
        "active_learners": len({t.user_id for t in in_window}),
        "observations": len(in_window),
        "delayed_retention": asdict(retention),
        "weekly": [
            {"week_start": week.isoformat(), **asdict(stats)}
            for week, stats in weekly_delayed_retention(traces, since=since)
        ],
        "err_k": {str(k): v for k, v in error_recurrence_by_attempt(objective).items()},
        "source_data_since": source_since.isoformat() if source_since else None,
        "productive_grading": await productive_grading_report(db, since, until),
    }
