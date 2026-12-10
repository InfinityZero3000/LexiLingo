"""Evaluate learning effectiveness: Hake's g, Cohen's d, ERR_k, delta-fsrs calibration.

Three modes, and a report always says which one produced it:

1. ``--from-db``: replay real ``learner_observation_events`` through
   ``evolve_state`` and score its recall predictions against answers it had not
   yet seen (calibration), plus error recurrence. Observed data, no Pre/Post.
2. ``--input <cohort_results.json>``: Pre/Post scores and traces collected from a
   real study.
3. ``--simulate``: a scheduling simulation. Simulated learners follow a memory
   model that is independent of the app's, identical in both arms; the arms
   differ only in *which* concept is reviewed, under the same review budget.
   ``--aa`` runs both arms on the same policy, the null check that the pipeline
   finds no difference where there is none. A simulated result is what the
   model's assumptions imply, never evidence about real learners.

Run:
    cd backend-service
    venv/bin/python3 -m scripts.eval_learning_outcomes --simulate
    venv/bin/python3 -m scripts.eval_learning_outcomes --from-db --since 2026-10-01
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.learner_state import ALGORITHM_VERSION, FORMAT_CONFIDENCE, LearnerStateSnapshot, evolve_state
from app.services.learning_effectiveness_eval import (
    CalibrationReport,
    CohortComparisonReport,
    LearnerEvalRecord,
    ObservationTrace,
    error_recurrence_after_first_error,
    error_recurrence_by_attempt,
    evaluate_calibration,
    evaluate_cohort_comparison,
    format_calibration_markdown,
    format_report_markdown,
)

MCQ_GUESS = 0.25
MCQ_CONFIDENCE = FORMAT_CONFIDENCE["multiple_choice"]


# ── Ground-truth learner, deliberately not the app's own model ───────────────
# Exponential forgetting with a spacing effect (a harder successful retrieval
# strengthens memory more), learning from feedback on every review. If this
# were evolve_state itself the scheduler would be graded by its own yardstick.


@dataclass
class TrueMemory:
    known: bool
    half_life_days: float
    last_seen: datetime | None


@dataclass(frozen=True, slots=True)
class SimConfig:
    n_per_group: int = 30
    n_concepts: int = 15
    study_days: int = 14
    reviews_per_day: int = 4
    retention_delay_days: int = 7
    seed: int = 42
    # "mcq": the original 15-item MCQ paper; "mixed": + one typed item per concept
    paper: str = "mcq"


def _recall(mem: TrueMemory, now: datetime) -> float:
    if not mem.known:
        return 0.0
    if mem.last_seen is None:
        return 1.0
    elapsed = max(0.0, (now - mem.last_seen).total_seconds() / 86_400.0)
    return math.exp(-math.log(2) * elapsed / mem.half_life_days)


def _answer_mcq(mem: TrueMemory, now: datetime, rng: random.Random) -> bool:
    return rng.random() < MCQ_GUESS + (1 - MCQ_GUESS) * _recall(mem, now)


def _paper_score(mems: Sequence[TrueMemory], at: datetime, rng: random.Random, paper: str) -> float:
    """Percent correct on the Pre/Post paper; a typed item has no guessing floor."""
    hits, items = 0, 0
    for m in mems:
        hits += _answer_mcq(m, at, rng)
        items += 1
        if paper == "mixed":
            hits += rng.random() < _recall(m, at)
            items += 1
    return round(100.0 * hits / items, 2)


def _study(mem: TrueMemory, now: datetime, ability: float, rng: random.Random) -> None:
    if not mem.known:
        if rng.random() < ability:
            mem.known, mem.half_life_days = True, 1.0
    else:
        r = _recall(mem, now)
        if rng.random() < r:
            mem.half_life_days *= 1.3 + 2.0 * (1.0 - r)
        else:
            mem.half_life_days = max(0.5, mem.half_life_days * 0.5)
    mem.last_seen = now


# ── Policies: same budget, different choice ──────────────────────────────────

Policy = Callable[[int, int, dict[int, LearnerStateSnapshot], datetime], list[int]]


def fixed_cycle_policy(day: int, budget: int, states: dict[int, LearnerStateSnapshot], now: datetime) -> list[int]:
    """Review concepts in a fixed rotation, ignoring performance."""
    n = len(states)
    return [(day * budget + i) % n for i in range(budget)]


def lexilingo_due_policy(day: int, budget: int, states: dict[int, LearnerStateSnapshot], now: datetime) -> list[int]:
    """Mirror ``get_due_concepts``: due first by ``next_review_at``, then unseen, then soonest due."""
    due = sorted(
        (c for c, s in states.items() if s.next_review_at is not None and s.next_review_at <= now),
        key=lambda c: states[c].next_review_at,
    )
    unseen = [c for c, s in states.items() if s.attempt_count == 0]
    later = sorted(
        (c for c, s in states.items() if s.next_review_at is not None and s.next_review_at > now),
        key=lambda c: states[c].next_review_at,
    )
    picked: list[int] = []
    for c in due + unseen + later:
        if c not in picked:
            picked.append(c)
        if len(picked) == budget:
            break
    return picked


POLICIES: dict[str, tuple[Policy, str]] = {
    "fixed_cycle": (fixed_cycle_policy, "Control: ôn xoay vòng cố định"),
    "lexilingo_due": (lexilingo_due_policy, f"Treatment: lịch ôn {ALGORITHM_VERSION}"),
}


def _make_population(cfg: SimConfig) -> list[tuple[float, list[TrueMemory], float]]:
    """One population, cloned into both arms so the learners — and their pre-test — are identical."""
    rng = random.Random(cfg.seed)
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    people = []
    for _ in range(cfg.n_per_group):
        ability = min(0.9, max(0.2, rng.gauss(0.55, 0.15)))
        prior_known = min(0.7, max(0.1, rng.gauss(0.4, 0.12)))
        mems = []
        for _ in range(cfg.n_concepts):
            known = rng.random() < prior_known
            mems.append(
                TrueMemory(
                    known=known,
                    half_life_days=rng.uniform(1.0, 6.0) if known else 1.0,
                    last_seen=t0 - timedelta(days=rng.uniform(1.0, 10.0)) if known else None,
                )
            )
        pre = _paper_score(mems, t0, rng, cfg.paper)
        people.append((ability, mems, pre))
    return people


def _run_arm(
    cohort: str,
    policy: Policy,
    population: list[tuple[float, list[TrueMemory], float]],
    cfg: SimConfig,
    arm_seed: int,
) -> tuple[list[LearnerEvalRecord], list[ObservationTrace], int]:
    rng = random.Random(arm_seed)
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    records, traces, reviews = [], [], 0
    for idx, (ability, template, pre) in enumerate(population, start=1):
        mems = [TrueMemory(m.known, m.half_life_days, m.last_seen) for m in template]
        uid = f"{cohort}_u{idx:02d}"
        states = {c: LearnerStateSnapshot() for c in range(cfg.n_concepts)}
        for day in range(cfg.study_days):
            now = t0 + timedelta(days=day, hours=1)
            for c in policy(day, cfg.reviews_per_day, states, now):
                correct = _answer_mcq(mems[c], now, rng)
                outcome = "correct" if correct else "incorrect"
                traces.append(ObservationTrace(uid, f"concept_{c:02d}", outcome, MCQ_CONFIDENCE, now))
                states[c] = evolve_state(states[c], outcome, MCQ_CONFIDENCE, now)
                _study(mems[c], now, ability, rng)
                reviews += 1
        test_at = t0 + timedelta(days=cfg.study_days + cfg.retention_delay_days)
        records.append(
            LearnerEvalRecord(
                user_id=uid,
                cohort=cohort,
                pre_score_pct=pre,
                post_score_pct=_paper_score(mems, test_at, rng, cfg.paper),
            )
        )
    return records, traces, reviews


@dataclass(frozen=True, slots=True)
class SimulationResult:
    report: CohortComparisonReport
    reviews_treatment: int
    reviews_control: int
    config: SimConfig


def run_simulation(
    cfg: SimConfig = SimConfig(),
    treatment_policy: str = "lexilingo_due",
    control_policy: str = "fixed_cycle",
) -> SimulationResult:
    population = _make_population(cfg)
    c_recs, c_traces, c_n = _run_arm("control", POLICIES[control_policy][0], population, cfg, cfg.seed + 1)
    t_recs, t_traces, t_n = _run_arm("treatment", POLICIES[treatment_policy][0], population, cfg, cfg.seed + 2)
    report = evaluate_cohort_comparison(
        c_recs + t_recs,
        t_traces,
        c_traces,
        seed=cfg.seed,
        data_source="simulated",
        treatment_label=POLICIES[treatment_policy][1],
        control_label=POLICIES[control_policy][1],
    )
    return SimulationResult(report, t_n, c_n, cfg)


def run_pipeline_verification(n_per_group: int = 20, seed: int = 42) -> CohortComparisonReport:
    """Back-compat name: the scheduling simulation at the given size."""
    return run_simulation(SimConfig(n_per_group=n_per_group, seed=seed)).report


# ── Observed data ────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ObservedReport:
    since: str | None
    n_events: int
    n_learners: int
    n_concepts: int
    excluded_test_accounts: int
    err_by_attempt: dict[int, float]
    err_after_first_error: dict[int, float]
    calibration: CalibrationReport


def summarize_observed(traces: Sequence[ObservationTrace], since: str | None = None, excluded: int = 0) -> ObservedReport:
    return ObservedReport(
        since=since,
        n_events=len(traces),
        n_learners=len({t.user_id for t in traces}),
        n_concepts=len({t.concept_id for t in traces}),
        excluded_test_accounts=excluded,
        err_by_attempt=error_recurrence_by_attempt(traces),
        err_after_first_error=error_recurrence_after_first_error(traces),
        calibration=evaluate_calibration(traces),
    )


def format_observed_markdown(r: ObservedReport) -> str:
    def fmt(d: dict[int, float]) -> str:
        return " · ".join(f"k={k}: {v * 100:.1f}%" for k, v in d.items()) or "—"

    warn = ""
    if r.n_learners < 30:
        warn = f"\n> ⚠️ Chỉ {r.n_learners} người học — quá ít để kết luận; dùng để kiểm tra đường ống, không để báo cáo hiệu quả.\n"
    return "\n".join(
        [
            "### Dữ liệu quan sát thật — delta-fsrs trên learner_observation_events (mỗi khái niệm theo phiên bản đã ghi nó)",
            "",
            "> Dữ liệu quan sát từ người học thật (đã loại tài khoản role `test`).",
            warn,
            f"- {r.n_events} quan sát · {r.n_learners} người học · {r.n_concepts} khái niệm"
            + (f" · từ {r.since}" if r.since else "")
            + f" · loại {r.excluded_test_accounts} tài khoản test",
            f"- Tỉ lệ sai ở lần gặp thứ k (ERR_k): {fmt(r.err_by_attempt)}",
            f"- Sai lặp lại, với điều kiện lần đầu sai: {fmt(r.err_after_first_error)}",
            "",
            format_calibration_markdown(r.calibration),
        ]
    )


async def load_observed_traces(since: datetime | None) -> tuple[list[ObservationTrace], int]:
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.models.learner_state import LearnerObservationEvent
    from app.models.rbac import Role
    from app.models.user import User

    async with AsyncSessionLocal() as session:
        test_ids = set(
            (
                await session.execute(
                    select(User.id).join(Role, User.role_id == Role.id).where(Role.slug == "test")
                )
            ).scalars()
        )
        stmt = select(
            LearnerObservationEvent.user_id,
            LearnerObservationEvent.concept_id,
            LearnerObservationEvent.outcome,
            LearnerObservationEvent.confidence,
            LearnerObservationEvent.observed_at,
            LearnerObservationEvent.question_format,
            LearnerObservationEvent.source,
        ).where(LearnerObservationEvent.outcome.in_(("correct", "incorrect")))
        if since is not None:
            stmt = stmt.where(LearnerObservationEvent.observed_at >= since)
        rows = (await session.execute(stmt)).all()

    traces = [
        ObservationTrace(
            str(u), c, o, max(0.0, min(1.0, float(conf))),
            at if at.tzinfo else at.replace(tzinfo=UTC), fmt, src,
        )
        for u, c, o, conf, at, fmt, src in rows
        if u not in test_ids
    ]
    excluded = len({u for u, *_ in rows if u in test_ids})
    return traces, excluded


def load_csv_traces(path: Path, include_test: bool = False) -> tuple[list[ObservationTrace], int]:
    """Read a pseudonymised export (uhash,is_test,concept_id,outcome,confidence,observed_at,...)."""
    import csv

    traces, test_users = [], set()
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["is_test"] in {"t", "true", "True", "1"}:
                test_users.add(row["uhash"])
                if not include_test:
                    continue
            if row["outcome"] not in {"correct", "incorrect"}:
                continue
            at = datetime.fromisoformat(row["observed_at"])
            traces.append(
                ObservationTrace(
                    row["uhash"],
                    row["concept_id"],
                    row["outcome"],
                    max(0.0, min(1.0, float(row["confidence"]))),
                    at if at.tzinfo else at.replace(tzinfo=UTC),
                    question_format=row.get("question_format") or None,
                )
            )
    return traces, len(test_users)


def load_from_json(path: Path) -> CohortComparisonReport:
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = [LearnerEvalRecord(**r) for r in payload["records"]]

    def traces(key: str) -> list[ObservationTrace]:
        return [
            ObservationTrace(
                user_id=t["user_id"],
                concept_id=t["concept_id"],
                outcome=t["outcome"],
                confidence=float(t["confidence"]),
                observed_at=datetime.fromisoformat(t["observed_at"]),
                question_format=t.get("question_format"),
            )
            for t in payload.get(key, [])
        ]

    return evaluate_cohort_comparison(records, traces("treatment_traces"), traces("control_traces"), data_source="observed")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate LexiLingo learning effectiveness outcomes.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path, help="Cohort Pre/Post JSON from a real study.")
    mode.add_argument("--simulate", action="store_true", help="Scheduling simulation (synthetic learners).")
    mode.add_argument("--verify-pipeline", action="store_true", help="Alias of --simulate.")
    mode.add_argument("--from-db", action="store_true", help="Calibration and ERR on real observations.")
    mode.add_argument("--from-csv", type=Path, help="Same as --from-db, from a pseudonymised CSV export.")
    mode.add_argument(
        "--from-study",
        action="store_true",
        help="The pre-registered within-learner analysis of the live study (learning_eval_* tables).",
    )
    parser.add_argument("--aa", action="store_true", help="With --simulate: both arms on the control policy.")
    parser.add_argument("--n", type=int, default=30, help="Simulated learners per arm.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--paper", choices=("mcq", "mixed"), default="mixed", help="With --simulate: Pre/Post paper.")
    parser.add_argument("--since", type=str, help="With --from-db: ISO date lower bound.")
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args()

    payload: dict
    if args.from_db:
        since = datetime.fromisoformat(args.since).replace(tzinfo=UTC) if args.since else None
        traces, excluded = asyncio.run(load_observed_traces(since))
        observed = summarize_observed(traces, args.since, excluded)
        print(format_observed_markdown(observed))
        payload = asdict(observed)
    elif args.from_study:
        from app.core.database import AsyncSessionLocal
        from app.services.learning_eval_analysis import analyse, format_study_markdown
        from app.services.learning_eval_report import export_rows, load_study

        async def _load():
            async with AsyncSessionLocal() as db:
                return await load_study(db)

        learners, flow = asyncio.run(_load())
        study = analyse(learners, flow)
        print(format_study_markdown(study))
        payload = {**study.to_dict(), "rows": export_rows(learners)}
    elif args.from_csv:
        traces, excluded = load_csv_traces(args.from_csv)
        observed = summarize_observed(traces, args.since, excluded)
        print(format_observed_markdown(observed))
        payload = asdict(observed)
    elif args.input:
        report = load_from_json(args.input)
        print(format_report_markdown(report))
        payload = report.to_dict()
    else:
        cfg = SimConfig(n_per_group=args.n, seed=args.seed, paper=args.paper)
        result = run_simulation(cfg, treatment_policy="fixed_cycle" if args.aa else "lexilingo_due")
        print(format_report_markdown(result.report))
        print(f"\n- Số lượt ôn: treatment {result.reviews_treatment}, control {result.reviews_control} (ngân sách bằng nhau)")
        payload = {"config": asdict(cfg), "aa": args.aa, "report": result.report.to_dict()}

    if args.output_json:
        args.output_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
