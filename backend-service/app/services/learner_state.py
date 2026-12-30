"""Learner concept-state evolution and persistence primitives."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import (
    LearnerConceptState,
    LearnerObservationEvent,
    LearnerStateProfile,
)
from app.models.user import User
from app.services.concept_ids import canonical_concept_id

# Named for what it is: an FSRS scheduler (power-law forgetting, stability,
# difficulty) driven by a delta-rule mastery update. It is deliberately *not*
# Bayesian Knowledge Tracing — there is no transition probability and no slip
# or guess parameter, so do not assume Bayesian properties when building on it.
# Guess noise is handled instead by scaling observation confidence, see
# FORMAT_CONFIDENCE.
#
# v4 fixed v3 rewarding cramming over spacing: 10 correct answers in five minutes
# reached mastery 0.95 and an 11-day interval, the same 10 spread over 63 days
# only 0.71. v3 multiplied mastery by R(t) before every update, so each on-time
# review first lost 10%, and it counted an answer given seconds after the last
# one as full evidence. See evolve_state.
#
# v5: a self-graded answer (flashcard Again/Hard/Good/Easy) schedules the
# review but no longer moves mastery. Nothing checked it, so a learner could
# raise "mastered" by pressing Easy; mastery now comes from graded answers only.
ALGORITHM_VERSION = "delta-fsrs-v5"
# The learning-effectiveness study was pre-registered on v3
# (docs/research/learning-eval-preregistration.md): its `eval:` concepts keep it.
STUDY_ALGORITHM_VERSION = "delta-fsrs-v3"
# Share of its evidence a correct answer keeps when it comes right after the
# last one; it keeps all of it once the scheduled interval has elapsed.
MASSED_EVIDENCE_FLOOR = 0.15
LEARNING_RATE = 0.45
MIN_MASTERY = 0.01
MAX_MASTERY = 0.99
MIN_STABILITY_DAYS = 0.25
MAX_STABILITY_DAYS = 3650.0
TARGET_RETENTION = 0.9
MAX_BATCH_CONCEPTS = 100
# Concepts owned by the learning-effectiveness study; see get_due_concepts_for_user.
STUDY_CONCEPT_PREFIX = "eval:"
# A chat turn's `skill:<skill>` observation only carries its CEFR skill payload
# (routes/learner_state._record_turn_skill_evidence). A skill is not a thing to
# recall, so it gets no concept row and is never scheduled for review.
SKILL_ANCHOR_PREFIX = "skill:"

# Chat is evidence for the "struggling" hint, never for mastery or the FSRS schedule.
CHAT_SOURCE = "chat"
CHAT_ERROR_WINDOW_DAYS = 14
MAX_OBSERVATION_BATCH = 100

# FSRS power-law forgetting curve: R(t) = (1 + FACTOR * t / S) ** DECAY.
# These two constants are what make R(S) == 0.9, so ``stability_days`` reads
# directly as "days until recall drops to 90%" and the review interval equals
# stability at the default target. v1 used an exponential curve whose interval
# worked out to stability * 0.105, so a concept needed ~200 days of stability
# to earn a 21-day interval while stability itself only grew ~1.1x per review —
# perfect recalls stayed pinned to the 6-hour floor for a dozen reviews.
FORGETTING_DECAY = -0.5
FORGETTING_FACTOR = 19 / 81

# First-observation stability, in days, spanning least→most decisive answer.
INITIAL_STABILITY_RECALL = (2.0, 6.0)
INITIAL_STABILITY_LAPSE = (0.4, 1.0)

STABILITY_GROWTH = 0.45
# Recalling a memory that has already decayed strengthens it more than drilling
# a fresh one; this is the spacing effect SM-2 cannot express at all.
SPACING_BONUS = 1.6
LAPSE_DECAY = 0.55
DIFFICULTY_EASE_STEP = 0.04
DIFFICULTY_LAPSE_STEP = 0.08

# SM-2 grading convention: 0-2 is a lapse, 3-5 is a recall.
GRADE_PASS_THRESHOLD = 3
MIN_GRADE_CONFIDENCE = 0.2

# How much a correct answer is worth as evidence, by question format.
#
# A four-option multiple choice answered correctly can be a guess a quarter of
# the time; a typed answer cannot. Without this the two counted the same, and
# mastery rose faster than the evidence justified — the role a guess parameter
# plays in Bayesian Knowledge Tracing, obtained here by scaling the confidence
# that ``evolve_state`` already accepts.
#
# Keys are the ``question_type`` values stored on QuestionAttempt and emitted by
# the content agent. Unknown formats get the neutral default.
FORMAT_CONFIDENCE = {
    "true_false": 0.45,      # 50% guess rate
    "multiple_choice": 0.65,  # ~25% guess rate
    "matching": 0.85,
    "reorder": 0.9,
    "fill_blank": 1.0,       # nothing to guess from
    "translate": 1.0,
    "translation": 1.0,
    # The learner's own Again/Hard/Good/Easy, which nothing checks: an "Easy"
    # weighed as much as a typed answer, and 18 of the 31 spaced reviews on
    # prod (2026-11-29) were these.
    "self_grade": 0.6,
}
DEFAULT_FORMAT_CONFIDENCE = 1.0
# A correct answer after a hint keeps this share of its format's weight: the hint leaves
# at most two options or states part of the answer, so it is never worth more than an
# unaided true/false. evolve_state is untouched and the event stores the result, so a
# replay agrees and ALGORITHM_VERSION does not change.
HINTED_CORRECT_WEIGHT = FORMAT_CONFIDENCE["true_false"]
# Formats nothing verified: they move stability and the review date, never mastery.
SCHEDULE_ONLY_FORMATS = frozenset({"self_grade"})


class TooManyConceptsError(ValueError):
    """Raised before issuing SQL when a batch exceeds its configured bound."""


@dataclass(frozen=True, slots=True)
class ObservationCleanupResult:
    payloads_eligible: int
    audit_rows_eligible: int
    payloads_cleared: int = 0
    audit_rows_deleted: int = 0
    cleanup_lag_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class ObservationInput:
    event_id: str
    user_id: UUID
    concept_id: str
    outcome: str
    confidence: float
    observed_at: datetime
    session_id: str | None = None
    payload: dict[str, Any] | None = None
    source: str | None = None
    question_format: str | None = None


def _label(value: Any, width: int) -> str | None:
    text = str(value).strip().lower()[:width] if value else ""
    return text or None


@dataclass(frozen=True, slots=True)
class BatchStateResult:
    state_epoch: int
    states: tuple[LearnerConceptState, ...]
    goal: str | None = None
    interest: str | None = None
    # The id the caller asked for, one per entry of ``states``: rows are stored
    # under the canonical id, callers look them up under their own.
    requested_ids: tuple[str, ...] = ()
    # Chat-diagnosed errors per requested id inside CHAT_ERROR_WINDOW_DAYS.
    chat_errors: dict[str, dict[str, Any]] = field(default_factory=dict)


def _clamp(lower: float, upper: float, value: float) -> float:
    return max(lower, min(upper, value))


def _retrievability(elapsed_days: float, stability_days: float) -> float:
    """Recall probability after ``elapsed_days`` under the power-law curve."""
    ratio = 1.0 + FORGETTING_FACTOR * elapsed_days / stability_days
    return _clamp(0.0, 1.0, ratio**FORGETTING_DECAY)


def _interval_days(stability_days: float) -> float:
    """Days until recall probability decays to ``TARGET_RETENTION``.

    Exact inverse of :func:`_retrievability`, so raising the retention target
    shortens intervals and lowering it lengthens them, with no separate
    constant to keep in sync.
    """
    span = TARGET_RETENTION ** (1.0 / FORGETTING_DECAY) - 1.0
    return max(MIN_STABILITY_DAYS, stability_days * span / FORGETTING_FACTOR)


def _spacing_weight(elapsed_days: float, stability_days: float) -> float:
    """How much of a correct answer is news: little right after the last one, all of it once due."""
    due_share = min(1.0, elapsed_days / _interval_days(stability_days))
    return MASSED_EVIDENCE_FLOOR + (1.0 - MASSED_EVIDENCE_FLOOR) * due_share


def algorithm_for(concept_id: str) -> str:
    """The update a concept's observations go through; replays must ask the same question."""
    if concept_id.startswith(STUDY_CONCEPT_PREFIX):
        return STUDY_ALGORITHM_VERSION
    return ALGORITHM_VERSION


def _initial_stability(outcome: str, confidence: float) -> float:
    """Seed stability for a concept's very first observation.

    v1 seeded every concept at a flat 1.0 days regardless of how the first
    answer went, so a perfect first recall and a blackout earned the same
    next-review date.
    """
    low, high = (
        INITIAL_STABILITY_RECALL if outcome == "correct" else INITIAL_STABILITY_LAPSE
    )
    span = high - low
    # Confidence is decisiveness, so it stretches a confident recall and
    # shortens a confident lapse — opposite directions, same input.
    value = low + span * confidence if outcome == "correct" else high - span * confidence
    return _clamp(MIN_STABILITY_DAYS, MAX_STABILITY_DAYS, value)


def grade_to_observation(quality: int) -> tuple[str, float]:
    """Map a 0-5 SM-2-style grade onto this engine's (outcome, confidence).

    ``confidence`` is how *decisive* an observation is, not how well the
    learner did. A blackout (0) and a perfect recall (5) are both strong
    evidence; a barely-failed (2) or barely-passed (3) answer is ambiguous.
    Passing ``quality / 5`` instead — as the vocabulary route used to — made a
    total blackout a zero-evidence no-op and punished a near-miss harder than
    a complete one.
    """
    if not 0 <= quality <= 5:
        raise ValueError("quality must be between 0 and 5")
    outcome = "correct" if quality >= GRADE_PASS_THRESHOLD else "incorrect"
    decisiveness = abs(quality - 2.5) / 2.5
    confidence = MIN_GRADE_CONFIDENCE + (1.0 - MIN_GRADE_CONFIDENCE) * decisiveness
    return outcome, _clamp(0.0, 1.0, confidence)


@dataclass(frozen=True, slots=True)
class LearnerStateSnapshot:
    """Database-independent state used by the deterministic update function."""

    mastery_probability: float = 0.5
    stability_days: float = 1.0
    difficulty: float = 0.5
    attempt_count: int = 0
    correct_count: int = 0
    error_count: int = 0
    last_interacted_at: datetime | None = None
    next_review_at: datetime | None = None
    state_version: int = 1
    algorithm_version: str = ALGORITHM_VERSION


def evolve_state(
    state: LearnerStateSnapshot,
    outcome: str,
    confidence: float,
    now: datetime,
    *,
    algorithm: str = ALGORITHM_VERSION,
    schedule_only: bool = False,
) -> LearnerStateSnapshot:
    """Apply one confidence-weighted observation against a power-law forgetting curve.

    Keeps a small sufficient state: a delta-rule mastery estimate plus an
    FSRS-style stability/difficulty pair, with no unbounded review history.
    ``confidence`` is the decisiveness of the observation (see
    :func:`grade_to_observation`), so it scales the update in whichever
    direction ``outcome`` points.

    Mastery is what has been learned; forgetting lives in R(t) alone, which the
    scheduler and the ai-service overlay already read. A correct answer counts
    in proportion to how far into its interval it came (:func:`_spacing_weight`);
    a wrong one always counts in full. ``algorithm`` = STUDY_ALGORITHM_VERSION
    replays v3, where mastery was multiplied by R(t) and every answer counted in full.
    ``schedule_only`` keeps mastery as it was and still moves stability, difficulty
    and the review date: the learner's own grade decides when to ask again, not
    what they know.
    """
    if outcome not in {"correct", "incorrect"}:
        raise ValueError("outcome must be 'correct' or 'incorrect'")
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if algorithm not in {ALGORITHM_VERSION, STUDY_ALGORITHM_VERSION}:
        raise ValueError(f"unknown algorithm {algorithm!r}")
    v3 = algorithm == STUDY_ALGORITHM_VERSION

    elapsed_days = 0.0
    if state.last_interacted_at is not None:
        elapsed_days = max(
            0.0,
            (now - state.last_interacted_at).total_seconds() / 86_400.0,
        )

    stability = _clamp(
        MIN_STABILITY_DAYS,
        MAX_STABILITY_DAYS,
        state.stability_days,
    )
    retrievability = _retrievability(elapsed_days, stability)
    prior_mastery = _clamp(
        MIN_MASTERY,
        MAX_MASTERY,
        state.mastery_probability * (retrievability if v3 else 1.0),
    )
    difficulty = _clamp(0.0, 1.0, state.difficulty)
    evidence = confidence * (1.0 - 0.35 * difficulty)
    if not v3 and outcome == "correct" and state.attempt_count > 0:
        evidence *= _spacing_weight(elapsed_days, stability)
    target = 1.0 if outcome == "correct" else 0.0
    posterior = (
        state.mastery_probability
        if schedule_only
        else _clamp(
            MIN_MASTERY,
            MAX_MASTERY,
            prior_mastery + evidence * LEARNING_RATE * (target - prior_mastery),
        )
    )

    if state.attempt_count == 0:
        next_stability = _initial_stability(outcome, confidence)
    elif outcome == "correct":
        growth = 1.0 + STABILITY_GROWTH * evidence * (1.0 - difficulty) * (
            1.0 + SPACING_BONUS * (1.0 - retrievability)
        )
        next_stability = stability * growth
    else:
        # A lapse has to land the concept back in relearning however long it
        # had grown: scaling alone would leave a 200-day memory 90 days out.
        next_stability = min(
            stability * (1.0 - LAPSE_DECAY * evidence),
            _initial_stability(outcome, confidence),
        )

    if outcome == "correct":
        next_difficulty = difficulty - DIFFICULTY_EASE_STEP * evidence
    else:
        next_difficulty = difficulty + DIFFICULTY_LAPSE_STEP * evidence

    next_stability = _clamp(MIN_STABILITY_DAYS, MAX_STABILITY_DAYS, next_stability)
    next_difficulty = _clamp(0.0, 1.0, next_difficulty)
    interval_days = _interval_days(next_stability)

    return replace(
        state,
        mastery_probability=posterior,
        stability_days=next_stability,
        difficulty=next_difficulty,
        attempt_count=state.attempt_count + 1,
        correct_count=state.correct_count + (outcome == "correct"),
        error_count=state.error_count + (outcome == "incorrect"),
        last_interacted_at=now,
        next_review_at=now + timedelta(days=interval_days),
        state_version=state.state_version + 1,
        algorithm_version=algorithm,
    )


def _snapshot_from_model(row: LearnerConceptState) -> LearnerStateSnapshot:
    return LearnerStateSnapshot(
        mastery_probability=row.mastery_probability,
        stability_days=row.stability_days,
        difficulty=row.difficulty,
        attempt_count=row.attempt_count,
        correct_count=row.correct_count,
        error_count=row.error_count,
        last_interacted_at=row.last_interacted_at,
        next_review_at=row.next_review_at,
        state_version=row.state_version,
        algorithm_version=row.algorithm_version,
    )


def _apply_snapshot(
    row: LearnerConceptState,
    snapshot: LearnerStateSnapshot,
    now: datetime,
) -> None:
    row.mastery_probability = snapshot.mastery_probability
    row.stability_days = snapshot.stability_days
    row.difficulty = snapshot.difficulty
    row.attempt_count = snapshot.attempt_count
    row.correct_count = snapshot.correct_count
    row.error_count = snapshot.error_count
    row.last_interacted_at = snapshot.last_interacted_at
    row.next_review_at = snapshot.next_review_at
    row.state_version = snapshot.state_version
    row.algorithm_version = snapshot.algorithm_version
    # Required explicitly because Core UPDATE/UPSERT paths do not trigger the
    # ORM-only ``onupdate`` callback.
    row.updated_at = now


def _validate_observation(observation: ObservationInput) -> None:
    if len(observation.event_id) != 64:
        raise ValueError("event_id must be a 64-character SHA-256 hex digest")
    try:
        int(observation.event_id, 16)
    except ValueError as exc:
        raise ValueError("event_id must be hexadecimal") from exc
    if not observation.concept_id or len(observation.concept_id) > 255:
        raise ValueError("concept_id must contain 1..255 characters")
    if observation.outcome not in {"correct", "incorrect"}:
        raise ValueError("outcome must be 'correct' or 'incorrect'")
    if not 0.0 <= observation.confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if observation.observed_at.tzinfo is None:
        raise ValueError("observed_at must be timezone-aware")


async def get_states_for_concepts(
    session: AsyncSession,
    user_id: UUID,
    concept_ids: list[str],
    *,
    limit: int = MAX_BATCH_CONCEPTS,
) -> BatchStateResult:
    """Read one sparse learner overlay with three bounded SELECTs.

    The first SELECT joins ``users`` so callers needing onboarding
    preferences (goal/interest) alongside the epoch get them for free —
    this is a hot, deadline-bounded RPC (ai-service polls it every chat
    turn), so a separate third round-trip for those two columns would
    silently break that latency budget.
    """
    ids = list(dict.fromkeys(concept_ids))
    if len(ids) > limit:
        raise TooManyConceptsError(f"at most {limit} concept IDs are allowed")
    if any(not concept_id or len(concept_id) > 255 for concept_id in ids):
        raise ValueError("concept IDs must contain 1..255 characters")

    profile_row = (
        await session.execute(
            select(LearnerStateProfile.state_epoch, User.goal, User.interest)
            .select_from(User)
            .outerjoin(LearnerStateProfile, LearnerStateProfile.user_id == User.id)
            .where(User.id == user_id)
        )
    ).first()
    epoch = profile_row.state_epoch if profile_row else None
    goal = profile_row.goal if profile_row else None
    interest = profile_row.interest if profile_row else None

    if not ids:
        return BatchStateResult(
            state_epoch=int(epoch or 0), states=(), goal=goal, interest=interest
        )

    canonical = {concept_id: canonical_concept_id(concept_id) for concept_id in ids}
    rows = (
        await session.scalars(
            select(LearnerConceptState).where(
                LearnerConceptState.user_id == user_id,
                LearnerConceptState.concept_id.in_(set(canonical.values())),
            )
        )
    ).all()
    by_id = {row.concept_id: row for row in rows}
    found = [concept_id for concept_id in ids if canonical[concept_id] in by_id]
    since = datetime.now(UTC) - timedelta(days=CHAT_ERROR_WINDOW_DAYS)
    error_rows = (
        await session.execute(
            select(
                LearnerObservationEvent.concept_id,
                func.count(),
                func.max(LearnerObservationEvent.observed_at),
            )
            .where(
                LearnerObservationEvent.user_id == user_id,
                LearnerObservationEvent.source == CHAT_SOURCE,
                LearnerObservationEvent.outcome == "incorrect",
                LearnerObservationEvent.observed_at >= since,
                LearnerObservationEvent.concept_id.in_(set(canonical.values())),
            )
            .group_by(LearnerObservationEvent.concept_id)
        )
    ).all()
    errors_by_id = {
        row[0]: {"count_14d": int(row[1]), "last_error_at": row[2]} for row in error_rows
    }
    chat_errors = {
        concept_id: errors_by_id[canonical[concept_id]]
        for concept_id in ids
        if canonical[concept_id] in errors_by_id
    }
    return BatchStateResult(
        state_epoch=int(epoch or 0),
        states=tuple(by_id[canonical[concept_id]] for concept_id in found),
        goal=goal,
        interest=interest,
        requested_ids=tuple(found),
        chat_errors=chat_errors,
    )


async def get_due_concepts_for_user(
    session: AsyncSession,
    user_id: UUID,
    *,
    now: datetime | None = None,
    limit: int = MAX_BATCH_CONCEPTS,
) -> list[LearnerConceptState]:
    """List concepts due for review for a user, across all concept types
    (vocabulary, grammar, mission) — unlike get_states_for_concepts, the
    caller does not need to know concept_ids in advance. Uses the existing
    ix_learner_state_user_due index (user_id, next_review_at).

    Study concepts (``eval:``) are left out: they belong to the
    learning-effectiveness study's practice arm, and surfacing them in the
    general review queue or the recommender would give that arm exposure the
    study does not measure."""
    now = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(LearnerConceptState)
            .where(
                LearnerConceptState.user_id == user_id,
                LearnerConceptState.next_review_at.is_not(None),
                LearnerConceptState.next_review_at <= now,
                ~LearnerConceptState.concept_id.startswith(STUDY_CONCEPT_PREFIX, autoescape=True),
                # Rows written before skill anchors stopped getting one.
                ~LearnerConceptState.concept_id.startswith(SKILL_ANCHOR_PREFIX, autoescape=True),
            )
            .order_by(LearnerConceptState.next_review_at.asc())
            .limit(min(limit, MAX_BATCH_CONCEPTS))
        )
    ).all()
    return list(rows)


async def stop_concept_reviews(session: AsyncSession, user_id: UUID, concept_id: str) -> None:
    """Take a concept out of the review queue; what was learned stays. The next graded answer schedules it again."""
    await session.execute(
        update(LearnerConceptState)
        .where(
            LearnerConceptState.user_id == user_id,
            LearnerConceptState.concept_id == canonical_concept_id(concept_id),
        )
        .values(next_review_at=None, updated_at=datetime.now(UTC))
    )


async def ingest_observations(
    session: AsyncSession,
    observations: list[ObservationInput],
    *,
    limit: int = MAX_OBSERVATION_BATCH,
) -> set[str]:
    """Durably enqueue observations, returning IDs inserted by this call.

    PostgreSQL conflict handling makes retries safe. The caller owns the
    transaction and must acknowledge only after commit.
    """
    if len(observations) > limit:
        raise ValueError(f"at most {limit} observations are allowed")
    for observation in observations:
        _validate_observation(observation)
    if not observations:
        return set()

    rows = [
        {
            "id": uuid4(),
            "event_id": item.event_id,
            "user_id": item.user_id,
            "session_id": item.session_id,
            "concept_id": canonical_concept_id(item.concept_id),
            "outcome": item.outcome,
            "confidence": item.confidence,
            "observed_at": item.observed_at,
            "payload": item.payload,
            "source": _label(item.source or (item.payload or {}).get("source"), 40),
            "question_format": _label(item.question_format, 32),
            "status": "pending",
            # Queue availability is server time, independent of client clock
            # skew in the pedagogical observation timestamp.
            "available_at": datetime.now(UTC),
        }
        for item in observations
    ]
    dialect = session.bind.dialect.name if session.bind else "postgresql"  # type: ignore[union-attr]
    if dialect != "postgresql":
        raise RuntimeError("learner observation ingestion requires PostgreSQL")

    statement = (
        pg_insert(LearnerObservationEvent)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(LearnerObservationEvent.event_id)
    )
    return set((await session.scalars(statement)).all())


async def bump_learner_state_epoch(
    session: AsyncSession,
    user_id: UUID,
    now: datetime,
) -> None:
    """Advance a learner's cache-invalidation epoch by one.

    Any personalized artifact (TraceCAG cache entries, KG-derived responses)
    that depends on ``learner:{user_id}:profile`` is versioned off this epoch,
    so bumping it here is what makes those artifacts refresh instead of
    silently going stale after learner state changes.
    """
    # SQLite (the unit tests) has the same upsert under its own dialect; the
    # Postgres path is unchanged.
    insert = sqlite_insert if session.bind.dialect.name == "sqlite" else pg_insert
    await session.execute(
        insert(LearnerStateProfile)
        .values(user_id=user_id, state_epoch=0, updated_at=now)
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    profile = await session.scalar(
        select(LearnerStateProfile)
        .where(LearnerStateProfile.user_id == user_id)
        .with_for_update()
    )
    if profile is None:  # pragma: no cover - defensive database invariant
        raise RuntimeError("learner state profile row was not created")
    profile.state_epoch += 1
    profile.updated_at = now


async def apply_observation_event(
    session: AsyncSession,
    event_db_id: UUID,
    *,
    now: datetime,
) -> bool:
    """Apply one claimed outbox event atomically with its learner epoch.

    Callers must use one event per transaction. Task 6's worker claims events
    in ``(user_id, concept_id, observed_at, event_id)`` order and retries
    serialization/deadlock errors. A late event is still useful evidence but
    must never move the learner clock backwards.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    event = await session.scalar(
        select(LearnerObservationEvent)
        .where(LearnerObservationEvent.id == event_db_id)
        .with_for_update()
    )
    if event is None or event.status == "applied":
        return False
    if event.status not in {"pending", "processing", "retry"}:
        raise ValueError(f"event status {event.status!r} is not applicable")

    if event.concept_id.startswith(SKILL_ANCHOR_PREFIX) or event.source == CHAT_SOURCE:
        # A skill payload was scored on ingest, and chat never moves mastery or
        # the schedule: the row stays as evidence for the struggling hint only.
        event.status = "applied"
        event.applied_at = now
        event.claimed_at = None
        event.last_error_code = None
        await session.flush()
        return True

    await session.execute(
        pg_insert(LearnerConceptState)
        .values(
            id=uuid4(),
            user_id=event.user_id,
            concept_id=event.concept_id,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "concept_id"])
    )
    state = await session.scalar(
        select(LearnerConceptState)
        .where(
            LearnerConceptState.user_id == event.user_id,
            LearnerConceptState.concept_id == event.concept_id,
        )
        .with_for_update()
    )
    if state is None:  # pragma: no cover - defensive database invariant
        raise RuntimeError("learner state row was not created")

    effective_observed_at = event.observed_at
    if state.last_interacted_at is not None:
        effective_observed_at = max(effective_observed_at, state.last_interacted_at)
    next_state = evolve_state(
        _snapshot_from_model(state),
        outcome=event.outcome,
        confidence=event.confidence,
        now=effective_observed_at,
        algorithm=algorithm_for(event.concept_id),
        schedule_only=event.question_format in SCHEDULE_ONLY_FORMATS,
    )
    _apply_snapshot(state, next_state, now)

    await bump_learner_state_epoch(session, event.user_id, now)

    event.status = "applied"
    event.applied_at = now
    event.claimed_at = None
    event.last_error_code = None
    await session.flush()
    return True


async def record_concept_observation(
    session: AsyncSession,
    *,
    user_id: UUID,
    concept_id: str,
    outcome: str,
    confidence: float,
    source: str,
    observed_at: datetime | None = None,
    session_id: str | None = None,
    question_format: str | None = None,
    hinted: bool = False,
) -> LearnerConceptState | None:
    """Enqueue one observation and apply it inside the caller's transaction.

    The synchronous path: vocabulary review, lesson answers, game lapses and
    exercise results all need the resulting mastery/next_review_at immediately
    in their own response, so they bypass the outbox worker. Returns the
    concept row so callers can read the new schedule off it.

    ``question_format`` discounts the observation when the format is guessable
    (see FORMAT_CONFIDENCE) — a correct four-option answer is weaker evidence
    than a typed one. Omit it for formats with nothing to guess from.
    ``hinted`` weakens a correct answer (HINTED_CORRECT_WEIGHT); a wrong one counts in full.

    Raises on failure — a caller that must not fail because of this (lesson
    answer submission) wraps the call in its own SAVEPOINT.
    """
    concept_id = canonical_concept_id(concept_id)
    now = observed_at or datetime.now(UTC)
    question_format = _label(question_format, 32)
    if question_format:
        confidence *= FORMAT_CONFIDENCE.get(question_format, DEFAULT_FORMAT_CONFIDENCE)
    if hinted and outcome == "correct":
        confidence *= HINTED_CORRECT_WEIGHT
    confidence = _clamp(0.0, 1.0, confidence)
    event_id = hashlib.sha256(
        f"{source}:{user_id}:{concept_id}:{now.isoformat()}".encode()
    ).hexdigest()

    await ingest_observations(
        session,
        [
            ObservationInput(
                event_id=event_id,
                user_id=user_id,
                concept_id=concept_id,
                outcome=outcome,
                confidence=confidence,
                observed_at=now,
                session_id=session_id,
                payload={"source": source},
                source=source,
                question_format=question_format,
            )
        ],
    )
    event_db_id = await session.scalar(
        select(LearnerObservationEvent.id).where(
            LearnerObservationEvent.event_id == event_id
        )
    )
    if event_db_id is not None:
        await apply_observation_event(session, event_db_id, now=now)

    return await session.scalar(
        select(LearnerConceptState).where(
            LearnerConceptState.user_id == user_id,
            LearnerConceptState.concept_id == concept_id,
        )
    )


async def cleanup_observation_events(
    session: AsyncSession,
    *,
    now: datetime,
    dry_run: bool = True,
    batch_size: int = 5000,
    archive_hook: Callable[[str, list[dict[str, Any]]], Awaitable[None]] | None = None,
) -> ObservationCleanupResult:
    """Bounded retention cleanup; pending/retry/dead rows are never deleted."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    limit = max(1, min(batch_size, 5000))
    payload_cutoff = now - timedelta(days=90)
    audit_cutoff = now - timedelta(days=365)
    payload_filter = (
        LearnerObservationEvent.status == "applied",
        LearnerObservationEvent.applied_at < payload_cutoff,
        LearnerObservationEvent.payload.is_not(None),
    )
    delete_filter = (
        LearnerObservationEvent.status == "applied",
        LearnerObservationEvent.applied_at < audit_cutoff,
    )
    payload_count = int(
        await session.scalar(select(func.count()).where(*payload_filter)) or 0
    )
    delete_count = int(
        await session.scalar(select(func.count()).where(*delete_filter)) or 0
    )
    oldest_applied = await session.scalar(
        select(func.min(LearnerObservationEvent.applied_at)).where(
            LearnerObservationEvent.status == "applied"
        )
    )
    cleanup_lag = (
        max(0.0, (now - oldest_applied).total_seconds()) if oldest_applied else 0.0
    )
    if dry_run:
        return ObservationCleanupResult(
            payload_count, delete_count, cleanup_lag_seconds=cleanup_lag
        )

    payload_ids = (
        select(LearnerObservationEvent.id)
        .where(*payload_filter)
        .order_by(LearnerObservationEvent.applied_at)
        .limit(limit)
        .scalar_subquery()
    )
    delete_id_query = (
        select(LearnerObservationEvent.id)
        .where(*delete_filter)
        .order_by(LearnerObservationEvent.applied_at)
        .limit(limit)
    )
    selected_delete_ids = list((await session.scalars(delete_id_query)).all())
    if archive_hook and selected_delete_ids:
        archive_rows = (
            await session.scalars(
                select(LearnerObservationEvent).where(
                    LearnerObservationEvent.id.in_(selected_delete_ids)
                )
            )
        ).all()
        await archive_hook(
            "learner-observation-audit-v1",
            [
                {
                    "event_id": row.event_id,
                    "user_id": str(row.user_id),
                    "concept_id": row.concept_id,
                    "applied_at": row.applied_at.isoformat() if row.applied_at else None,
                }
                for row in archive_rows
            ],
        )
    cleared = await session.execute(
        update(LearnerObservationEvent)
        .where(LearnerObservationEvent.id.in_(payload_ids))
        .values(payload=None)
        .execution_options(synchronize_session=False)
    )
    deleted = await session.execute(
        delete(LearnerObservationEvent)
        .where(LearnerObservationEvent.id.in_(selected_delete_ids))
        .execution_options(synchronize_session=False)
    )
    return ObservationCleanupResult(
        payload_count,
        delete_count,
        payloads_cleared=max(0, int(cleared.rowcount or 0)),
        audit_rows_deleted=max(0, int(deleted.rowcount or 0)),
        cleanup_lag_seconds=cleanup_lag,
    )
