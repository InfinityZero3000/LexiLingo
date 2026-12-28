"""Conservative historical reward reconciliation; never invent or re-award XP.

Only persisted, unambiguous source events may fill missing ledger entries. An
unexplained legacy balance is reported, never converted into a fictional award.
Attempt-only lesson evidence is admitted only when all known events explain
exactly the whole account balance. Old lesson transactions could persist a
finished attempt before crediting XP, so an unrelated legacy balance must not
be used to infer that a particular lesson was paid. Projection repair is allowed
only once the ledger explains the entire account, and only raises missing XP.
Source rows are pruned after 400 days (retention_service), so older gaps cannot be rebuilt.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.core.client_time import server_attempt_ms
from app.core.learner_time import CUTOVER, learner_clock
from app.core.weeks import week_start_of
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.games import GameSession, XPTransaction
from app.models.gamification import ChallengeRewardClaim, LeaderboardEntry
from app.models.progress import DailyActivity, LessonAttempt, LessonCompletion
from app.models.user import User
from app.services.level_service import calculate_numeric_level
from app.services.rank_service import apply_rank_info_to_user, rank_for_user
from app.services.streak_service import open_cohort
from app.services.xp_service import NON_LEAGUE_SOURCES, challenge_source_id, lock_reward_user


# A claim and the XP row it paid are written in one transaction, seconds apart at most.
CLAIM_PAYMENT_WINDOW = timedelta(seconds=60)


def _utc(value: datetime) -> datetime:
    return (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )


async def reconcile_rewards(db: AsyncSession, user_id: UUID, *, apply: bool = False) -> dict:
    """Return the same proposed repairs in dry-run/apply; caller owns commit.

    Apply mode locks the account against live reward writers. It stages ledger
    backfills and safe XP-only projection repairs; it never changes total_xp,
    lesson/review counts, study time, or streak history.
    """
    user = await db.get(User, user_id)
    if user is None:
        raise ValueError("User not found")
    if apply:
        user = await lock_reward_user(db, user)
    clock = learner_clock(user)
    ledger = list(
        (await db.scalars(select(XPTransaction).where(XPTransaction.user_id == user_id))).all()
    )
    existing = {(row.source, row.source_id) for row in ledger}
    attempts = list(
        (
            await db.scalars(
                select(LessonAttempt)
                .where(
                    LessonAttempt.user_id == user_id,
                    LessonAttempt.passed.is_(True),
                    LessonAttempt.finished_at.is_not(None),
                )
                .order_by(LessonAttempt.finished_at, LessonAttempt.id)
            )
        ).all()
    )
    claims = list(
        (
            await db.scalars(
                select(ChallengeRewardClaim).where(
                    ChallengeRewardClaim.user_id == user_id,
                )
            )
        ).all()
    )
    games = list(
        (
            await db.scalars(
                select(GameSession).where(
                    GameSession.user_id == user_id,
                    GameSession.xp_awarded.is_(True),
                    GameSession.completed_at.is_not(None),
                    GameSession.xp_earned > 0,
                )
            )
        ).all()
    )
    candidates = []
    unresolved = []
    lessons = defaultdict(list)
    for attempt in attempts:
        lessons[str(attempt.lesson_id)].append(attempt)
    # Old attempts are pruned; the completion they left still explains the row they were paid with.
    completed = await db.scalars(select(LessonCompletion.lesson_id).where(LessonCompletion.user_id == user_id))
    known_lesson_keys = set(lessons) | {str(row.id) for row in attempts} | {str(i) for i in completed}
    unknown_lesson_keys = any(
        row.source == "lesson" and row.source_id not in known_lesson_keys for row in ledger
    )
    for lesson_id, history in lessons.items():
        if ("lesson", lesson_id) in existing or any(
            ("lesson", str(row.id)) in existing for row in history
        ):
            continue
        paid = [row for row in history if (row.xp_earned or 0) > 0]
        # Older code sometimes left a per-answer XP tally on repeated attempts.
        # Multiple positive attempts are ambiguous; don't sum or guess a winner.
        if unknown_lesson_keys or len(paid) != 1 or paid[0].id != history[0].id:
            unresolved.append(
                {
                    "source": "lesson",
                    "source_id": lesson_id,
                    "reason": "ambiguous_or_missing_award_evidence",
                }
            )
            continue
        row = paid[0]
        candidates.append(
            dict(
                source="lesson",
                source_id=lesson_id,
                amount=row.xp_earned,
                base_amount=row.xp_earned,
                multiplier=1.0,
                source_detail="lesson_completion",
                duration_seconds=server_attempt_ms(row.time_spent_ms, row.started_at, row.finished_at) // 1000,
                created_at=_utc(row.finished_at),
                counts_toward_daily_cap=False,
                learner_day=clock.day_of(_utc(row.finished_at)),
            )
        )
    quest_payments = [row for row in ledger if row.source == "daily_challenge"]
    for claim in claims:
        if (claim.xp_reward or 0) <= 0:
            continue
        claimed_at = _utc(claim.claimed_at)
        # The XP row the claim paid, whatever key and zone it was written under: the clock
        # here knows only the last zone change, so a key rebuilt from it can miss an older one.
        if any(
            row.source_detail == claim.challenge_id
            and abs(_utc(row.created_at) - claimed_at) <= CLAIM_PAYMENT_WINDOW
            for row in quest_payments
        ):
            continue
        claim_date = _utc(claim.claim_date)
        # Before CUTOVER a claim's day was its UTC date (keys `<id>:<UTC date>`, then `daily:...`).
        day = claim_date.date() if claim_date < CUTOVER else clock.day_of(claim_date)
        legacy_id = f"{claim.challenge_id}:{claim_date.date().isoformat()}"
        source_id = challenge_source_id(claim.challenge_id, day)
        if ("daily_challenge", legacy_id) in existing or ("daily_challenge", source_id) in existing:
            continue
        candidates.append(
            dict(
                source="daily_challenge",
                source_id=source_id,
                amount=claim.xp_reward,
                base_amount=claim.xp_reward,
                multiplier=1.0,
                source_detail=claim.challenge_id,
                created_at=claimed_at,
                counts_toward_daily_cap=False,
                learner_day=day,
            )
        )
    for game in games:
        if ("game", str(game.id)) in existing:
            continue
        candidates.append(
            dict(
                source="game",
                source_id=str(game.id),
                amount=game.xp_earned,
                base_amount=game.xp_earned,
                multiplier=1.0,
                source_detail=game.game_type,
                duration_seconds=game.duration_seconds,
                created_at=_utc(game.completed_at),
                counts_toward_daily_cap=True,
                learner_day=clock.day_of(_utc(game.completed_at)),
            )
        )
    by_key = defaultdict(list)
    for row in candidates:
        by_key[(row["source"], row["source_id"])].append(row)
    candidates = []
    for (source, source_id), rows in by_key.items():
        if len(rows) == 1:
            candidates.extend(rows)
        else:
            unresolved.append(
                {"source": source, "source_id": source_id, "reason": "duplicate_source_evidence"}
            )
    ledger_total = sum(row.amount for row in ledger)
    candidate_total = sum(row["amount"] for row in candidates)
    account_total = user.total_xp or 0
    if ledger_total + candidate_total != account_total:
        confirmed_candidates = []
        for row in candidates:
            if row["source"] == "lesson":
                unresolved.append(
                    {
                        "source": "lesson",
                        "source_id": row["source_id"],
                        "reason": "unconfirmed_lesson_credit",
                        "amount": row["amount"],
                        "date": row["created_at"].date().isoformat(),
                        "created_at": row["created_at"].isoformat(),
                    }
                )
            else:
                # Claim/game completion records are atomic reward evidence;
                # an old lesson attempt alone is not.
                confirmed_candidates.append(row)
        candidates = confirmed_candidates
        candidate_total = sum(row["amount"] for row in candidates)
    # Amounts may have been staged on an attempt/claim before a crashed old
    # transaction actually credited the account. Never grant that XP implicitly.
    if ledger_total + candidate_total > account_total:
        unresolved.append(
            {
                "reason": "evidence_exceeds_account_balance",
                "xp": ledger_total + candidate_total - account_total,
            }
        )
        candidates = []
        candidate_total = 0
    projected_total = ledger_total + candidate_total
    residual = account_total - projected_total
    if residual:
        unresolved.append({"reason": "unexplained_legacy_balance", "xp": residual})

    # The learner day stamped on each award.
    expected_daily = defaultdict(int)
    for row in ledger:
        expected_daily[row.learner_day] += row.amount
    for row in candidates:
        expected_daily[row["learner_day"]] += row["amount"]
    daily_rows = {
        row.activity_date: row
        for row in (
            await db.scalars(select(DailyActivity).where(DailyActivity.user_id == user_id))
        ).all()
    }
    daily_total_before = sum(row.xp_earned or 0 for row in daily_rows.values())
    derived_before = {
        name: getattr(user, name)
        for name in (
            "numeric_level",
            "rank",
            "rank_score",
            "rank_level_score",
            "rank_proficiency_score",
        )
    }
    numeric_after = calculate_numeric_level(account_total)
    rank_after = rank_for_user(user, numeric_level=numeric_after)
    derived_after = {
        "numeric_level": numeric_after,
        "rank": rank_after.rank.value,
        "rank_score": rank_after.score,
        "rank_level_score": rank_after.level_score,
        "rank_proficiency_score": rank_after.proficiency_score,
    }
    weekly_rows = {
        _utc(row.week_start): row
        for row in (
            await db.scalars(select(LeaderboardEntry).where(LeaderboardEntry.user_id == user_id))
        ).all()
    }
    # The week counts league XP: base XP, nothing for achievements (record_xp_reward).
    expected_weekly = defaultdict(int)
    for source, created_at, amount, base in [
        (row.source, _utc(row.created_at), row.amount, row.base_amount) for row in ledger
    ] + [
        (row["source"], row["created_at"], row["amount"], row["base_amount"]) for row in candidates
    ]:
        if source in NON_LEAGUE_SOURCES:
            continue
        expected_weekly[week_start_of(created_at)] += min(amount, amount if base is None else base)
    repairs = []
    if residual == 0:
        # Any excess indicates a historical date/aggregation disagreement; keep
        # the entire projection untouched for manual inspection in that case.
        daily_excess = any(
            (row.xp_earned or 0) > expected_daily[day] for day, row in daily_rows.items()
        )
        weekly_excess = any(
            (row.xp_earned or 0) > expected_weekly[week] for week, row in weekly_rows.items()
        )
        for kind, excess, expected, rows in (
            ("daily", daily_excess, expected_daily, daily_rows),
            ("weekly", weekly_excess, expected_weekly, weekly_rows),
        ):
            if excess:
                unresolved.append({"reason": f"{kind}_projection_exceeds_ledger"})
                continue
            for key, amount in expected.items():
                old = (rows[key].xp_earned or 0) if key in rows else 0
                if old != amount:
                    row = rows.get(key)
                    row_id = (
                        row.id
                        if row
                        else uuid5(
                            NAMESPACE_URL, f"lexilingo:reconcile:{kind}:{user_id}:{key.isoformat()}"
                        )
                    )
                    repair = {
                        "projection": kind,
                        "id": str(row_id),
                        "date": key.isoformat(),
                        "before": old,
                        "after": amount,
                        "created": row is None,
                    }
                    if kind == "daily":
                        repair["goal_before"] = bool(row.daily_goal_met) if row else False
                        repair["goal_after"] = repair["goal_before"] or amount >= (
                            (row.daily_goal_xp or 20) if row else 20
                        )
                    repairs.append(repair)
                    if apply:
                        if row is None:
                            if kind == "daily":
                                row = DailyActivity(
                                    id=row_id,
                                    user_id=user_id,
                                    activity_date=key,
                                    xp_earned=amount,
                                )
                            else:
                                row = LeaderboardEntry(
                                    id=row_id,
                                    user_id=user_id,
                                    week_start=key,
                                    week_end=key + timedelta(days=7),
                                    league=derived_after["rank"],
                                    # A seat like any first award, not a cohort of its own.
                                    cohort=await open_cohort(db, key, derived_after["rank"]),
                                    xp_earned=amount,
                                )
                            db.add(row)
                        else:
                            row.xp_earned = amount
                        if kind == "daily" and amount >= (row.daily_goal_xp or 20):
                            row.daily_goal_met = True
    for row in candidates:
        # Backfills know the credited amount/time, not the historical level
        # transition. Preserve unknown snapshots explicitly for guarded undo.
        row.update(level_before=None, level_after=None, leveled_up=False)
        row["id"] = uuid5(
            NAMESPACE_URL, f"lexilingo:reconcile:xp:{user_id}:{row['source']}:{row['source_id']}"
        )
    if apply:
        for row in candidates:
            db.add(XPTransaction(user_id=user_id, **row))
        # Derived numeric level/rank are safe to repair from the unchanged total.
        for name, value in derived_after.items():
            setattr(user, name, value)
        await db.flush()
    return {
        "version": 1,
        "action": "reconcile",
        "user_id": str(user_id),
        "apply": apply,
        "account_xp": account_total,
        "ledger_xp_before": ledger_total,
        "daily_xp_before": daily_total_before,
        "candidate_xp": candidate_total,
        "residual_xp": residual,
        "lesson_credit_policy": "A unique first-pass positive lesson attempt is accepted only when all known ledger/source evidence exactly explains the whole account balance; unrelated legacy residual is never attributed to a lesson. Exact matching cannot prove every historical transaction, so review the dry-run evidence before apply.",
        "ledger_backfills": [
            {
                **row,
                "id": str(row["id"]),
                "created_at": row["created_at"].isoformat(),
                "learner_day": row["learner_day"].isoformat(),
            }
            for row in candidates
        ],
        "projection_repairs": repairs,
        "unresolved": unresolved,
        "derived_before": derived_before,
        "derived_after": derived_after,
        "undo_policy": "Use --undo-report with this committed apply report; changed rows cause refusal. Subsequent activity counters are preserved.",
    }


async def undo_reward_reconciliation(
    db: AsyncSession, report: dict, *, apply: bool = False
) -> dict:
    """Guarded undo of one apply report. Validate every value before any edit.

    Account XP must still equal the unchanged original balance. New projection
    rows are retained at their old zero XP so later non-XP activity is preserved.
    A transaction with any changed value is refused as a whole.
    """
    if report.get("version") != 1 or report.get("action") != "reconcile" or not report.get("apply"):
        raise ValueError("Undo requires a version 1 reconciliation apply report")
    user_id = UUID(report["user_id"])
    user = await db.get(User, user_id)
    if user is None:
        raise ValueError("User no longer exists")
    user = await lock_reward_user(db, user)
    if user.total_xp != report["account_xp"]:
        raise ValueError("Account XP changed after reconciliation; refusing undo")
    after = report.get("derived_after")
    if not isinstance(after, dict) or set(after) != set(report.get("derived_before", {})):
        raise ValueError("Missing derived-state snapshots")
    for name, value in after.items():
        if name not in {
            "numeric_level",
            "rank",
            "rank_score",
            "rank_level_score",
            "rank_proficiency_score",
        }:
            raise ValueError("Unexpected derived field")
        if getattr(user, name) != value:
            raise ValueError(f"Derived field {name} changed; refusing undo")
    ledger_rows = []
    for snapshot in report["ledger_backfills"]:
        row = await db.get(XPTransaction, UUID(snapshot["id"]))
        if row is None or row.user_id != user_id:
            raise ValueError("Inserted ledger row is missing or belongs to another user")
        for field in (
            "source",
            "source_id",
            "amount",
            "base_amount",
            "multiplier",
            "source_detail",
            "counts_toward_daily_cap",
            "level_before",
            "level_after",
            "leveled_up",
        ):
            if getattr(row, field) != snapshot[field]:
                raise ValueError(f"Ledger {field} changed; refusing undo")
        if _utc(row.created_at) != datetime.fromisoformat(snapshot["created_at"]):
            raise ValueError("Ledger timestamp changed; refusing undo")
        if row.duration_seconds != snapshot.get("duration_seconds"):
            raise ValueError("Ledger duration changed; refusing undo")
        ledger_rows.append(row)
    projection_rows = []
    for snapshot in report["projection_repairs"]:
        kind = snapshot["projection"]
        if kind not in {"daily", "weekly"}:
            raise ValueError("Unknown projection kind")
        model = DailyActivity if kind == "daily" else LeaderboardEntry
        row = await db.get(model, UUID(snapshot["id"]))
        if row is None or row.user_id != user_id or row.xp_earned != snapshot["after"]:
            raise ValueError("Projection changed; refusing undo")
        actual_date = (
            row.activity_date.isoformat() if kind == "daily" else _utc(row.week_start).isoformat()
        )
        if actual_date != snapshot["date"]:
            raise ValueError("Projection date changed; refusing undo")
        if kind == "daily" and bool(row.daily_goal_met) != snapshot["goal_after"]:
            raise ValueError("Daily goal changed; refusing undo")
        projection_rows.append((row, snapshot))
    if apply:
        for row in ledger_rows:
            await db.delete(row)
        for row, snapshot in projection_rows:
            row.xp_earned = snapshot["before"]
            if snapshot["projection"] == "daily":
                row.daily_goal_met = snapshot["goal_before"]
        rank_now = user.rank
        for name, value in report["derived_before"].items():
            setattr(user, name, value)
        # The rank never goes down: keep the current tier and re-derive its scores.
        user.rank = rank_now
        apply_rank_info_to_user(user, rank_for_user(user))
        await db.flush()
    return {
        "version": 1,
        "action": "undo",
        "user_id": str(user_id),
        "apply": apply,
        "original_operation_id": report.get("operation_id"),
        "ledger_rows": len(ledger_rows),
        "projection_rows": len(projection_rows),
    }
