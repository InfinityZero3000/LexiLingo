"""Read-only daily/final production study snapshot. Never creates participants or sends reminders."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.proficiency import ExerciseAttempt
from app.models.user import User
from app.services.learning_eval_analysis import analyse, format_study_markdown
from app.services.learning_eval_campaign import is_real_account
from app.services.learning_eval_report import export_rows, load_study
from app.services.learning_eval_service import papers_ready


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("Timestamp must include a timezone")
    return parsed.astimezone(UTC)


def utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def snapshot(start: datetime, end: datetime, *, final: bool = False, as_of: datetime | None = None) -> dict:
    if end <= start:
        raise ValueError("Campaign end must follow campaign start")
    collected_at = datetime.now(UTC)
    now = as_of or collected_at
    if now.utcoffset() is None or now > collected_at:
        raise ValueError("as_of must include timezone and cannot be in the future")
    async with AsyncSessionLocal() as db:
        learners, flow = await load_study(db, now, campaign_start=start, campaign_end=end)
        ready = await papers_ready(db)
        rows = (await db.execute(
            select(LearningEvalEnrollment, User)
            .join(User, User.id == LearningEvalEnrollment.user_id)
            .where(LearningEvalEnrollment.consented_at >= start, LearningEvalEnrollment.consented_at < end,
                   LearningEvalEnrollment.consented_at <= now)
        )).all()
        eligible = {e.user_id: e for e, u in rows if is_real_account(u) and e.withdrawal_scope != "delete"}
        pre_times = {
            a.user_id: utc(a.submitted_at)
            for a in (await db.execute(select(LearningEvalAttempt).where(
                LearningEvalAttempt.form == "pre", LearningEvalAttempt.status == "submitted",
                LearningEvalAttempt.submitted_at <= now,
            ))).scalars()
            if a.user_id in eligible and a.submitted_at is not None
        }
        # Count unique participant-days, not requests; exercise_type separates
        # practice from the Pre-test's initial concept observations.
        practice_days: dict[int, set] = {day: set() for day in range(6)}
        for event in (await db.execute(select(ExerciseAttempt).where(
            ExerciseAttempt.exercise_type == "learning_eval_practice",
            ExerciseAttempt.attempted_at >= start,
            ExerciseAttempt.attempted_at <= now,
        ))).scalars():
            if event.user_id not in pre_times:
                continue
            day = int((utc(event.attempted_at) - pre_times[event.user_id]).total_seconds() // 86400)
            if day in practice_days:
                practice_days[day].add(event.user_id)
        report = {
            "schema_version": 1,
            "data_source": "production_observed" if settings.is_production else "nonproduction_observed",
            "campaign_id": settings.LEARNING_EVAL_CAMPAIGN_ID or None,
            "collected_at": collected_at.isoformat(),
            "as_of": now.isoformat(),
            "enrollment_start": start.isoformat(),
            "enrollment_end_exclusive": end.isoformat(),
            # Last Pre-test can be submitted up to 45 min + 60s grace after close.
            "latest_on_time_followup_end": (end + timedelta(days=10, minutes=46)).isoformat(),
            "papers_ready": ready,
            "readiness": "ready" if ready else "blocked_missing_papers",
            "analysis_status": "outcomes_available" if learners else "insufficient_outcomes",
            "analysis_stage": "followup_complete" if now >= end + timedelta(days=10, minutes=46) else "provisional",
            "flow": flow,
            "practice_retention": [
                {"day_since_pre": day, "participants_practiced": len(ids),
                 "participants_reached_day": sum(now >= pre + timedelta(days=day) for pre in pre_times.values())}
                for day, ids in practice_days.items()
            ],
            "limitations": [
                "Participation and retention counts are observational; no synthetic users are created.",
                "No outcomes means insufficient evidence, not zero learning effect.",
                "Recruitment timestamps identify this cohort; one account can enroll only once across campaigns.",
            ],
        }
        if final:
            analysis = await asyncio.to_thread(analyse, learners, flow, n_draws=5000)
            report["analysis"] = analysis.to_dict()
            report["markdown"] = format_study_markdown(analysis)
            report["rows"] = export_rows(learners)
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-start", type=timestamp, default=settings.LEARNING_EVAL_ENROLLMENT_OPENS_AT)
    parser.add_argument("--campaign-end", type=timestamp, default=settings.LEARNING_EVAL_ENROLLMENT_CLOSES_AT)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--as-of", type=timestamp, help="Freeze observations at this inclusive timestamp")
    args = parser.parse_args()
    if args.campaign_start is None or args.campaign_end is None or args.campaign_end <= args.campaign_start:
        parser.error("Provide explicit ordered campaign dates or configure enrollment dates")

    async def run():
        try:
            return await snapshot(args.campaign_start, args.campaign_end, final=args.final, as_of=args.as_of)
        finally:
            await engine.dispose()

    report = asyncio.run(run())
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output_json:
        fd, temporary = tempfile.mkstemp(prefix=".study-", dir=args.output_json.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                output.write(payload + "\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, args.output_json)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    else:
        print(payload)
    if not report["papers_ready"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
