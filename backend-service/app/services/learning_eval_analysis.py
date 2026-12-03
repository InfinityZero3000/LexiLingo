"""Pre-registered analysis of the within-learner study (pure; the loader is in learning_eval_report).

Primary estimand, per learner: mean Pre→Post change on *practice* concepts
minus the same on *control* concepts. Averaged over learners, with a
bootstrap CI over learners and a randomisation test that re-draws each
learner's assignment with the very procedure that made it
(``stratified_assignment``). Under the sharp null — practising a concept
changes nothing — every re-drawn assignment was equally likely and the
outcomes would have been the same, so the test is exact without any model.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field

from app.services.learning_eval_study import CONTROL, PRACTICE, stratified_assignment


@dataclass(frozen=True, slots=True)
class StudyLearner:
    learner: str  # pseudonymous
    assignment: Mapping[str, str]
    skill: Mapping[str, str]
    pre: Mapping[str, float]
    post: Mapping[str, float]
    late: bool = False
    days_since_pre: float | None = None
    practice_answers: int = 0
    # A sensitivity analysis scores only these concepts, but the assignment is
    # still re-drawn over all of them: that is the procedure that actually ran.
    only: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class Estimate:
    label: str
    n_learners: int
    mean_effect: float | None
    ci95_low: float | None
    ci95_high: float | None
    d_z: float | None
    p_randomization: float | None
    n_draws: int


@dataclass(frozen=True, slots=True)
class StudyReport:
    primary: Estimate
    sensitivity: tuple[Estimate, ...]
    pre_mean_pct: float | None
    post_mean_pct: float | None
    practice_gain_mean: float | None
    control_gain_mean: float | None
    dose_mean: float | None
    flow: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def learner_effect(
    assignment: Mapping[str, str],
    pre: Mapping[str, float],
    post: Mapping[str, float],
    only: frozenset[str] | None = None,
) -> float | None:
    """Mean gain on practice concepts minus mean gain on control concepts; None if an arm is empty."""
    gains: dict[str, list[float]] = {PRACTICE: [], CONTROL: []}
    for concept, arm in assignment.items():
        if only is not None and concept not in only:
            continue
        if concept in pre and concept in post and arm in gains:
            gains[arm].append(post[concept] - pre[concept])
    if not gains[PRACTICE] or not gains[CONTROL]:
        return None
    return sum(gains[PRACTICE]) / len(gains[PRACTICE]) - sum(gains[CONTROL]) / len(gains[CONTROL])


def _restrict(learner: StudyLearner, keep: set[str]) -> StudyLearner:
    return StudyLearner(
        learner=learner.learner,
        assignment=learner.assignment,
        skill=learner.skill,
        pre=learner.pre,
        post=learner.post,
        late=learner.late,
        days_since_pre=learner.days_since_pre,
        practice_answers=learner.practice_answers,
        only=frozenset(keep),
    )


MAX_REDRAWS = 1000


def _redrawn_effect(lr: StudyLearner, rng: random.Random) -> float:
    """One re-drawn assignment's effect, conditioned like the observed one was.

    A learner enters an estimate only if their *observed* assignment left both
    arms non-empty (within ``only``); a re-draw that empties an arm is rejected
    and drawn again, rather than counted as 0 — zeros would pull the reference
    distribution toward 0 and make p too small in the sensitivity analyses.
    """
    for _ in range(MAX_REDRAWS):
        redrawn = stratified_assignment(lr.skill, lr.pre, rng.randrange(2**31 - 1))
        effect = learner_effect(redrawn, lr.pre, lr.post, lr.only)
        if effect is not None:
            return effect
    # Practically unreachable (the observed assignment is itself a valid draw).
    return learner_effect(lr.assignment, lr.pre, lr.post, lr.only) or 0.0


def estimate(
    label: str,
    learners: Sequence[StudyLearner],
    *,
    n_boot: int = 4000,
    n_draws: int = 5000,
    seed: int = 20261202,
) -> Estimate:
    effects = [(lr, learner_effect(lr.assignment, lr.pre, lr.post, lr.only)) for lr in learners]
    usable = [(lr, e) for lr, e in effects if e is not None]
    n = len(usable)
    if n == 0:
        return Estimate(label, 0, None, None, None, None, None, 0)
    values = [e for _, e in usable]
    mean = sum(values) / n

    rng = random.Random(seed)
    if n > 1:
        boots = sorted(sum(rng.choice(values) for _ in range(n)) / n for _ in range(n_boot))
        low, high = boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot) - 1]
        sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
        d_z = mean / sd if sd > 1e-12 else None
    else:
        low = high = d_z = None

    # Randomisation test: re-run each learner's own assignment procedure.
    extreme = 0
    for _ in range(n_draws):
        draw_mean = 0.0
        for lr, _ in usable:
            draw_mean += _redrawn_effect(lr, rng)
        if abs(draw_mean / n) >= abs(mean) - 1e-12:
            extreme += 1
    p = (extreme + 1) / (n_draws + 1)

    return Estimate(
        label=label,
        n_learners=n,
        mean_effect=round(mean, 4),
        ci95_low=None if low is None else round(low, 4),
        ci95_high=None if high is None else round(high, 4),
        d_z=None if d_z is None else round(d_z, 3),
        p_randomization=round(p, 4),
        n_draws=n_draws,
    )


def analyse(
    learners: Sequence[StudyLearner],
    flow: Mapping[str, int] | None = None,
    *,
    n_boot: int = 4000,
    n_draws: int = 5000,
) -> StudyReport:
    kw = {"n_boot": n_boot, "n_draws": n_draws}
    primary = estimate("primary_itt", learners, **kw)
    no_ceiling = [_restrict(lr, {c for c, v in lr.pre.items() if v < 1.0}) for lr in learners]
    on_time = [lr for lr in learners if not lr.late]
    sensitivity = (
        estimate("excluding_concepts_at_ceiling_on_pre", no_ceiling, **kw),
        estimate("on_time_post_only", on_time, **kw),
    )

    def pct(field_name: str) -> float | None:
        scores = [
            100.0 * sum(getattr(lr, field_name).values()) / len(getattr(lr, field_name))
            for lr in learners
            if getattr(lr, field_name)
        ]
        return round(sum(scores) / len(scores), 2) if scores else None

    def arm_gain(arm: str) -> float | None:
        gains = [
            lr.post[c] - lr.pre[c]
            for lr in learners
            for c, a in lr.assignment.items()
            if a == arm and c in lr.pre and c in lr.post
        ]
        return round(sum(gains) / len(gains), 4) if gains else None

    return StudyReport(
        primary=primary,
        sensitivity=sensitivity,
        pre_mean_pct=pct("pre"),
        post_mean_pct=pct("post"),
        practice_gain_mean=arm_gain(PRACTICE),
        control_gain_mean=arm_gain(CONTROL),
        dose_mean=round(sum(lr.practice_answers for lr in learners) / len(learners), 2) if learners else None,
        flow=dict(flow or {}),
    )


def format_study_markdown(report: StudyReport) -> str:
    def row(e: Estimate) -> str:
        if e.mean_effect is None:
            return f"| {e.label} | {e.n_learners} | — | — | — | — |"
        ci = "—" if e.ci95_low is None else f"[{e.ci95_low:+.3f}; {e.ci95_high:+.3f}]"
        dz = "—" if e.d_z is None else f"{e.d_z:.2f}"
        return f"| {e.label} | {e.n_learners} | {e.mean_effect:+.3f} | {ci} | {dz} | {e.p_randomization:.4f} |"

    flow = " · ".join(f"{k}: {v}" for k, v in report.flow.items()) or "—"
    lines = [
        "### Nghiên cứu trong-người-học: luyện tập so với không luyện (dữ liệu quan sát thật)",
        "",
        f"- Luồng người tham gia: {flow}",
        f"- Điểm trung bình: Pre {report.pre_mean_pct}% → Post {report.post_mean_pct}% "
        "(mô tả — lẫn hiệu ứng làm bài lần hai, không phải ước lượng chính)",
        f"- Mức tăng trung bình theo khái niệm: luyện {report.practice_gain_mean} · đối chứng {report.control_gain_mean}",
        f"- Liều luyện tập trung bình: {report.dose_mean} câu/người",
        "",
        "| Phân tích | n | Hiệu ứng (luyện − đối chứng) | KTC 95% (bootstrap) | d_z | p (ngẫu nhiên hoá) |",
        "|---|---:|---:|---:|---:|---:|",
        row(report.primary),
        *[row(e) for e in report.sensitivity],
        "",
        "Hiệu ứng là chênh lệch mức tăng điểm khái niệm (thang 0–1) giữa khái niệm được luyện và không luyện "
        "trong cùng người học. Đây là so sánh luyện tập với không luyện, không phải so sánh lịch ôn FSRS với "
        "một lịch ôn khác.",
    ]
    return "\n".join(lines)
