"""Monitoring for shadow grading: a bounded daily rollup, a health report and alerts.

Every number the admin sees or an alert fires on comes from `ProductiveGradeDailyStat`
(one row per day, skill, level and outcome), so it costs the same whether ten answers
were graded or ten million. Raw grades live on `QuestionAttempt` for `RAW_RETENTION_DAYS`
and are then cleared; the rollup stays.
"""

from __future__ import annotations

import html
import math
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.productive_label import ProductiveLabelItem
from app.models.progress import LessonAttempt, ProductiveGradeDailyStat, QuestionAttempt
from app.services import ops_errors
from app.services.learning_effectiveness_eval import wilson_interval

RAW_RETENTION_DAYS = 180
PRUNE_BATCH = 5000
PRUNE_MAX_BATCHES = 20
PASS_SCORE = 70.0

OUTCOME_GRADED = "graded"
OUTCOME_SKIPPED = "skipped_cap"
OUTCOME_SKIPPED_LEVEL = "skipped_level"
SKIPPED_OUTCOMES = frozenset({OUTCOME_SKIPPED, OUTCOME_SKIPPED_LEVEL})
VALID_CEFR = frozenset({"A1", "A2", "B1", "B2", "C1", "C2"})
OUTCOME_OTHER = "other"
UNREACHABLE = "grader_unreachable"
ABSTAIN_REASONS = frozenset(
    {
        "near_empty", "prompt_copy", "stuffing", "not_english", "malformed_model_output",
        "timeout", "grading_error", "invalid_answer_type", "low_stt_conf", "silence",
        "missing_reference", "upload_too_large", "unsupported_audio", "too_long",
        "stt_unavailable", "invalid_score", UNREACHABLE,
    }
)

ALERT_WINDOW_DAYS = 2
ALERT_MIN_N = 20
ALERT_UNREACHABLE_RATE = 0.20
ALERT_ABSTAIN_LOWER_BOUND = 0.40
ALERT_MEAN_LATENCY_MS = 20_000
ALERT_COOLDOWN_SECONDS = 12 * 3600
ALERT_KEY = "ops:prodgrade:alert:{kind}"
THRESHOLDS = {
    "window_days": ALERT_WINDOW_DAYS,
    "min_n": ALERT_MIN_N,
    "unreachable_rate": ALERT_UNREACHABLE_RATE,
    "abstain_lower_bound": ALERT_ABSTAIN_LOWER_BOUND,
    "mean_latency_ms": ALERT_MEAN_LATENCY_MS,
    "cooldown_hours": ALERT_COOLDOWN_SECONDS // 3600,
    "daily_cap": None,
}


def _today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(UTC).date()


def skill_of_grade(grade: dict[str, Any]) -> str:
    stored = grade.get("skill")
    if stored in ("writing", "speaking"):
        return stored
    return "speaking" if str(grade.get("rubric_version") or "").startswith("read-aloud") else "writing"


def outcome_of(grade: dict[str, Any]) -> tuple[str, bool, float]:
    """(outcome, passed, score) for one stored grade; a malformed grade counts as an abstain."""
    score = grade.get("score")
    valid = isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score)
    if grade.get("abstain") or not valid:
        reason = str(grade.get("abstain_reason") or "") if grade.get("abstain") else "invalid_score"
        return (reason if reason in ABSTAIN_REASONS else OUTCOME_OTHER), False, 0.0
    return OUTCOME_GRADED, bool(grade.get("pass")), float(score)


def _upsert_for(db: AsyncSession):
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        return sqlite_insert
    return pg_insert


async def _add(
    db: AsyncSession, *, day: date, skill: str, cefr: str, outcome: str,
    n: int = 1, passed: int = 0, score: float = 0.0, latency_ms: int = 0,
) -> None:
    statement = _upsert_for(db)(ProductiveGradeDailyStat).values(
        day=day, skill=skill, cefr=cefr, outcome=outcome, n=n, passed=passed,
        score_sum=score, latency_ms_sum=latency_ms,
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=["day", "skill", "cefr", "outcome"],
            set_={
                "n": ProductiveGradeDailyStat.n + statement.excluded.n,
                "passed": ProductiveGradeDailyStat.passed + statement.excluded.passed,
                "score_sum": ProductiveGradeDailyStat.score_sum + statement.excluded.score_sum,
                "latency_ms_sum": ProductiveGradeDailyStat.latency_ms_sum + statement.excluded.latency_ms_sum,
            },
        )
    )


async def record_grade(
    db: AsyncSession, *, skill: str, cefr: str, grade: dict[str, Any], latency_ms: int,
    now: datetime | None = None,
) -> None:
    """Add one stored grade to today's rollup. Call it in the transaction that stores the grade."""
    outcome, passed, score = outcome_of(grade)
    await _add(
        db, day=_today(now), skill=skill, cefr=cefr.upper()[:2], outcome=outcome,
        passed=int(passed), score=score, latency_ms=max(0, int(latency_ms)),
    )


async def record_skip(
    db: AsyncSession, *, skill: str, cefr: str, outcome: str = OUTCOME_SKIPPED, now: datetime | None = None
) -> None:
    await _add(db, day=_today(now), skill=skill, cefr=cefr.upper()[:2], outcome=outcome)


async def daily_cap_reached(db: AsyncSession, now: datetime | None = None) -> bool:
    cap = settings.LESSON_PRODUCTIVE_GRADING_DAILY_CAP
    if cap <= 0:
        return False
    used = await db.scalar(
        select(func.coalesce(func.sum(ProductiveGradeDailyStat.n), 0)).where(
            ProductiveGradeDailyStat.day == _today(now),
            ProductiveGradeDailyStat.outcome.not_in(SKIPPED_OUTCOMES),
        )
    )
    return int(used or 0) >= cap


@dataclass(frozen=True)
class Alert:
    kind: str
    message: str


def aggregate(rows: list[ProductiveGradeDailyStat]) -> dict[str, Any]:
    counted = [r for r in rows if r.outcome not in SKIPPED_OUTCOMES]
    n = sum(r.n for r in counted)
    graded_rows = [r for r in counted if r.outcome == OUTCOME_GRADED]
    graded = sum(r.n for r in graded_rows)
    abstained = n - graded
    reasons = Counter()
    for r in counted:
        if r.outcome != OUTCOME_GRADED:
            reasons[r.outcome] += r.n
    low, high = wilson_interval(abstained, n) if n else (None, None)
    return {
        "n": n,
        "graded": graded,
        "abstained": abstained,
        "skipped": dict(Counter({r.outcome: r.n for r in rows if r.outcome in SKIPPED_OUTCOMES})),
        "abstain_rate": abstained / n if n else None,
        "abstain_ci": [low, high] if n else None,
        "abstain_reasons": dict(reasons),
        "unreachable_rate": reasons[UNREACHABLE] / n if n else None,
        "pass_rate": sum(r.passed for r in graded_rows) / graded if graded else None,
        "mean_score": sum(r.score_sum for r in graded_rows) / graded if graded else None,
        "mean_latency_ms": sum(r.latency_ms_sum for r in counted) / n if n else None,
    }


def detect_alerts(window: dict[str, Any]) -> list[Alert]:
    if window["n"] < ALERT_MIN_N:
        return []
    alerts = []
    if (window["unreachable_rate"] or 0) >= ALERT_UNREACHABLE_RATE:
        alerts.append(Alert("unreachable", f"ai-service unreachable for {window['unreachable_rate']:.0%} of {window['n']} gradings"))
    low = (window["abstain_ci"] or [0, 0])[0] or 0
    if low > ALERT_ABSTAIN_LOWER_BOUND:
        alerts.append(Alert("abstain", f"abstain rate {window['abstain_rate']:.0%} of {window['n']} gradings (95% lower bound {low:.0%})"))
    if (window["mean_latency_ms"] or 0) > ALERT_MEAN_LATENCY_MS:
        alerts.append(Alert("latency", f"mean grading time {window['mean_latency_ms'] / 1000:.1f}s over {window['n']} gradings"))
    return alerts


async def health_report(db: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    today = _today(now)
    rows = list(
        (
            await db.execute(
                select(ProductiveGradeDailyStat).where(
                    ProductiveGradeDailyStat.day > today - timedelta(days=30)
                )
            )
        ).scalars()
    )

    def within(days: int) -> list[ProductiveGradeDailyStat]:
        return [r for r in rows if r.day > today - timedelta(days=days)]

    by_day: dict[date, list[ProductiveGradeDailyStat]] = defaultdict(list)
    by_cell: dict[tuple[str, str], list[ProductiveGradeDailyStat]] = defaultdict(list)
    for r in rows:
        by_day[r.day].append(r)
        by_cell[(r.skill, r.cefr)].append(r)
    series = []
    for day in sorted(by_day):
        agg = aggregate(by_day[day])
        series.append({"day": day.isoformat(), **{k: agg[k] for k in ("n", "graded", "abstained", "abstain_rate", "mean_latency_ms")}})
    by_skill_cefr = []
    for (skill, cefr), cell in sorted(by_cell.items()):
        agg = aggregate(cell)
        if agg["graded"]:
            by_skill_cefr.append(
                {"skill": skill, "cefr": cefr, "n": agg["graded"], "mean_score": agg["mean_score"], "pass_rate": agg["pass_rate"]}
            )
    last = max((r.day for r in rows if r.outcome not in SKIPPED_OUTCOMES), default=None)
    return {
        "mode": settings.LESSON_PRODUCTIVE_GRADING_MODE,
        "thresholds": {**THRESHOLDS, "daily_cap": settings.LESSON_PRODUCTIVE_GRADING_DAILY_CAP},
        "windows": {"1d": aggregate(within(1)), "7d": aggregate(within(7)), "30d": aggregate(rows)},
        "alert_window": aggregate(within(ALERT_WINDOW_DAYS)),
        "series": series,
        "by_skill_cefr": by_skill_cefr,
        "last_graded_day": last.isoformat() if last else None,
    }


async def window_coverage(db: AsyncSession, since: datetime, until: datetime) -> dict[str, Any]:
    """Coverage for the analytics report: abstain rate with its interval, reasons, scores by skill and level."""
    rows = list(
        (
            await db.execute(
                select(ProductiveGradeDailyStat).where(
                    ProductiveGradeDailyStat.day >= _today(since),
                    ProductiveGradeDailyStat.day <= _today(until),
                )
            )
        ).scalars()
    )
    agg = aggregate(rows)
    cells: dict[tuple[str, str], list[ProductiveGradeDailyStat]] = defaultdict(list)
    for r in rows:
        cells[(r.skill, r.cefr)].append(r)
    by_cell = []
    for (skill, cefr), cell in sorted(cells.items()):
        part = aggregate(cell)
        if part["graded"]:
            by_cell.append(
                {"skill": skill, "cefr": cefr, "n": part["graded"], "mean_score": part["mean_score"], "pass_rate": part["pass_rate"]}
            )
    learners = await db.scalar(
        select(func.count(func.distinct(LessonAttempt.user_id)))
        .select_from(QuestionAttempt)
        .join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id)
        .where(QuestionAttempt.productive_graded_at >= since, QuestionAttempt.productive_graded_at < until)
    )
    return {
        "n": agg["n"],
        "graded": agg["graded"],
        "abstained": agg["abstained"],
        "abstain_rate": agg["abstain_rate"],
        "abstain_ci": agg["abstain_ci"],
        "abstain_reasons": agg["abstain_reasons"],
        "by_skill_cefr": by_cell,
        "learners": int(learners or 0),
    }


def render_alert(alerts: list[Alert]) -> tuple[str, str, str]:
    subject = f"[LexiLingo] Shadow grading: {len(alerts)} alert{'s' if len(alerts) != 1 else ''}"
    link = ops_errors.admin_link()
    text = "\n".join([*(f"- {a.message}" for a in alerts), f"Details: {link}"])
    body = "".join(f"<li>{html.escape(a.message)}</li>" for a in alerts)
    page = (
        f'<html><body><ul style="font:14px sans-serif">{body}</ul>'
        f'<p style="font:13px sans-serif"><a href="{html.escape(link)}">Open Operations</a></p></body></html>'
    )
    return subject, text, page


async def run_health_check(db: AsyncSession, redis: Any, now: datetime | None = None) -> dict[str, Any]:
    if settings.LESSON_PRODUCTIVE_GRADING_MODE == "off":
        return {"skipped": "mode off"}
    window = aggregate(
        list(
            (
                await db.execute(
                    select(ProductiveGradeDailyStat).where(
                        ProductiveGradeDailyStat.day > _today(now) - timedelta(days=ALERT_WINDOW_DAYS)
                    )
                )
            ).scalars()
        )
    )
    alerts = detect_alerts(window)
    fresh = [
        a for a in alerts
        if await redis.set(ALERT_KEY.format(kind=a.kind), "1", nx=True, ex=ALERT_COOLDOWN_SECONDS)
    ]
    sent: list[str] = []
    if fresh:
        cfg = await ops_errors.get_report_settings(db)
        if cfg["enabled"]:
            subject, text, page = render_alert(fresh)
            sent = await ops_errors.send_report(cfg["recipients"], subject, text, page)
    return {"n": window["n"], "alerts": [a.kind for a in alerts], "mailed": len(sent)}


async def prune_raw_grades(db: AsyncSession, now: datetime | None = None) -> int:
    """Clear grades older than RAW_RETENTION_DAYS in batches; the daily rollup is untouched.

    A labelled item keeps its scores and grade snapshot but loses the learner's answer text 180 days after the
    learner wrote it, not after the rating.
    """
    cutoff = (now or datetime.now(UTC)) - timedelta(days=RAW_RETENTION_DAYS)
    await db.execute(
        update(ProductiveLabelItem)
        .where(ProductiveLabelItem.answered_at < cutoff, ProductiveLabelItem.answer_text.is_not(None))
        .values(answer_text=None)
    )
    await db.commit()
    cleared = 0
    for _ in range(PRUNE_MAX_BATCHES):
        ids = list(
            (
                await db.execute(
                    select(QuestionAttempt.id)
                    .where(QuestionAttempt.productive_graded_at < cutoff)
                    .limit(PRUNE_BATCH)
                )
            ).scalars()
        )
        if not ids:
            break
        await db.execute(
            update(QuestionAttempt)
            .where(QuestionAttempt.id.in_(ids))
            .values(productive_grade=None, productive_graded_at=None)
        )
        await db.commit()
        cleared += len(ids)
        if len(ids) < PRUNE_BATCH:
            break
    return cleared


async def user_grading_summary(db: AsyncSession, user_id: uuid.UUID, recent: int = 10) -> dict[str, Any]:
    """One learner's shadow grades still held (RAW_RETENTION_DAYS); scores only, never the answer text."""
    rows = (
        await db.execute(
            select(QuestionAttempt.productive_grade, QuestionAttempt.productive_graded_at)
            .join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id)
            .where(LessonAttempt.user_id == user_id, QuestionAttempt.productive_grade.is_not(None))
            .order_by(QuestionAttempt.productive_graded_at.desc())
            .limit(500)
        )
    ).all()
    per_skill: dict[str, dict[str, Any]] = {}
    items = []
    for grade, graded_at in rows:
        if not isinstance(grade, dict):
            continue
        skill = skill_of_grade(grade)
        outcome, passed, score = outcome_of(grade)
        bucket = per_skill.setdefault(
            skill, {"graded": 0, "abstained": 0, "passed": 0, "score_sum": 0.0, "last_graded_at": None}
        )
        if outcome == OUTCOME_GRADED:
            bucket["graded"] += 1
            bucket["passed"] += int(passed)
            bucket["score_sum"] += score
        else:
            bucket["abstained"] += 1
        if bucket["last_graded_at"] is None and graded_at is not None:
            bucket["last_graded_at"] = graded_at.isoformat()
        if len(items) < recent:
            items.append(
                {
                    "skill": skill, "graded_at": graded_at.isoformat() if graded_at else None,
                    "outcome": outcome, "score": score if outcome == OUTCOME_GRADED else None,
                    "passed": passed if outcome == OUTCOME_GRADED else None,
                }
            )
    skills = [
        {
            "skill": skill, "graded": b["graded"], "abstained": b["abstained"],
            "mean_score": b["score_sum"] / b["graded"] if b["graded"] else None,
            "pass_rate": b["passed"] / b["graded"] if b["graded"] else None,
            "last_graded_at": b["last_graded_at"],
        }
        for skill, b in sorted(per_skill.items())
    ]
    return {"retention_days": RAW_RETENTION_DAYS, "skills": skills, "recent": items}
