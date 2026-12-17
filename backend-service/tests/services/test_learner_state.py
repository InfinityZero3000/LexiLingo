"""Tests for the deterministic learner-state evolution algorithm."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.services.learner_state import (
    ALGORITHM_VERSION,
    SCHEDULE_ONLY_FORMATS,
    STUDY_ALGORITHM_VERSION,
    algorithm_for,
    INITIAL_STABILITY_LAPSE,
    INITIAL_STABILITY_RECALL,
    TARGET_RETENTION,
    FORMAT_CONFIDENCE,
    LearnerStateSnapshot,
    ObservationInput,
    TooManyConceptsError,
    _interval_days,
    _retrievability,
    _validate_observation,
    apply_observation_event,
    bump_learner_state_epoch,
    evolve_state,
    get_due_concepts_for_user,
    get_states_for_concepts,
    grade_to_observation,
    ingest_observations,
)

NOW = datetime(2026, 7, 12, 12, 0, tzinfo=UTC)


def prior(**overrides) -> LearnerStateSnapshot:
    values = {
        "mastery_probability": 0.5,
        "stability_days": 3.0,
        "difficulty": 0.5,
        "attempt_count": 0,
        "correct_count": 0,
        "error_count": 0,
        "last_interacted_at": NOW - timedelta(days=1),
        "state_version": 1,
    }
    values.update(overrides)
    return LearnerStateSnapshot(**values)


def test_low_confidence_evidence_moves_mastery_less() -> None:
    low = evolve_state(prior(), outcome="incorrect", confidence=0.2, now=NOW)
    high = evolve_state(prior(), outcome="incorrect", confidence=0.9, now=NOW)

    assert abs(low.mastery_probability - 0.5) < abs(high.mastery_probability - 0.5)


@pytest.mark.parametrize("outcome", ["correct", "incorrect"])
def test_mastery_and_scheduler_values_are_bounded(outcome: str) -> None:
    result = evolve_state(
        prior(mastery_probability=0.99, stability_days=0.25),
        outcome=outcome,
        confidence=1.0,
        now=NOW,
    )

    assert 0.01 <= result.mastery_probability <= 0.99
    assert result.stability_days >= 0.25
    assert 0.0 <= result.difficulty <= 1.0
    assert result.next_review_at > NOW


def test_correct_and_incorrect_evidence_update_counts_and_direction() -> None:
    correct = evolve_state(prior(), outcome="correct", confidence=1.0, now=NOW)
    incorrect = evolve_state(prior(), outcome="incorrect", confidence=1.0, now=NOW)

    assert correct.mastery_probability > incorrect.mastery_probability
    assert correct.correct_count == 1 and correct.error_count == 0
    assert incorrect.correct_count == 0 and incorrect.error_count == 1
    assert correct.attempt_count == incorrect.attempt_count == 1
    assert correct.state_version == incorrect.state_version == 2


def test_v3_still_decays_mastery_for_the_preregistered_study() -> None:
    recent = evolve_state(prior(last_interacted_at=NOW), "correct", 0.0, NOW, algorithm=STUDY_ALGORITHM_VERSION)
    stale_prior = prior(last_interacted_at=NOW - timedelta(days=30))
    stale = evolve_state(stale_prior, "correct", 0.0, NOW, algorithm=STUDY_ALGORITHM_VERSION)

    assert stale.mastery_probability < recent.mastery_probability
    assert stale == evolve_state(stale_prior, "correct", 0.0, NOW, algorithm=STUDY_ALGORITHM_VERSION)
    assert stale.algorithm_version == "delta-fsrs-v3"


@pytest.mark.parametrize("outcome", ["correct", "incorrect"])
def test_schedule_only_moves_the_review_date_but_never_mastery(outcome: str) -> None:
    start = prior(mastery_probability=0.4, attempt_count=2, last_interacted_at=NOW - timedelta(days=3))
    graded = evolve_state(start, outcome, 0.9, NOW)
    self_graded = evolve_state(start, outcome, 0.9, NOW, schedule_only=True)

    assert self_graded.mastery_probability == start.mastery_probability
    assert self_graded.stability_days == graded.stability_days
    assert self_graded.difficulty == graded.difficulty
    assert self_graded.next_review_at == graded.next_review_at
    assert self_graded.attempt_count == start.attempt_count + 1


def test_a_first_self_graded_answer_schedules_without_inventing_mastery() -> None:
    first = evolve_state(LearnerStateSnapshot(), "correct", 1.0, NOW, schedule_only=True)

    assert first.mastery_probability == LearnerStateSnapshot().mastery_probability
    assert first.next_review_at > NOW
    assert first.algorithm_version == "delta-fsrs-v5"


def test_only_the_learners_own_grade_is_schedule_only() -> None:
    assert SCHEDULE_ONLY_FORMATS == {"self_grade"}


def test_forgetting_lives_in_retrievability_not_in_mastery() -> None:
    """v3 took 10% off mastery before every on-time review, so spaced practice plateaued at 0.71."""
    recent = evolve_state(prior(last_interacted_at=NOW), "correct", 0.0, NOW)
    stale_prior = prior(last_interacted_at=NOW - timedelta(days=30))
    stale = evolve_state(stale_prior, "correct", 0.0, NOW)

    assert stale.mastery_probability == recent.mastery_probability
    assert stale == evolve_state(stale_prior, "correct", 0.0, NOW)
    assert stale.algorithm_version == ALGORITHM_VERSION


def _ten_correct(gaps) -> LearnerStateSnapshot:
    state, at = LearnerStateSnapshot(), NOW
    for gap in gaps:
        at += gap(state)
        state = evolve_state(state, "correct", 0.52, at)
    return state


def test_spaced_practice_beats_cramming() -> None:
    """The same ten correct MCQ answers: v3 gave cramming 0.95 and spacing 0.71."""
    crammed = _ten_correct([lambda s: timedelta(seconds=30)] * 10)
    spaced = _ten_correct(
        [lambda s: timedelta(days=_interval_days(s.stability_days)) if s.attempt_count else timedelta(0)] * 10
    )

    assert spaced.mastery_probability > crammed.mastery_probability
    assert spaced.stability_days > crammed.stability_days
    assert crammed.mastery_probability < 0.8
    assert _interval_days(crammed.stability_days) < 6.0


def test_a_lapse_counts_in_full_however_soon_it_comes() -> None:
    crammed = _ten_correct([lambda s: timedelta(seconds=30)] * 10)
    right_after = evolve_state(crammed, "incorrect", 0.8, crammed.last_interacted_at + timedelta(seconds=30))
    much_later = evolve_state(crammed, "incorrect", 0.8, crammed.last_interacted_at + timedelta(days=20))

    assert right_after.mastery_probability == much_later.mastery_probability < crammed.mastery_probability


def test_study_concepts_keep_the_preregistered_algorithm() -> None:
    assert algorithm_for("eval:grammar:past_simple") == STUDY_ALGORITHM_VERSION
    assert algorithm_for("grammar:past_simple") == ALGORITHM_VERSION
    with pytest.raises(ValueError, match="unknown algorithm"):
        evolve_state(prior(), "correct", 0.5, NOW, algorithm="bkt-fsrs-v1")


def test_late_observation_policy_never_regresses_learner_clock() -> None:
    current = prior(last_interacted_at=NOW)
    effective_time = max(NOW - timedelta(days=2), current.last_interacted_at)
    result = evolve_state(current, "incorrect", 0.8, effective_time)

    assert result.last_interacted_at == NOW


@pytest.mark.parametrize(
    ("quality", "expected_outcome"),
    [(0, "incorrect"), (1, "incorrect"), (2, "incorrect"), (3, "correct"), (4, "correct"), (5, "correct")],
)
def test_grade_maps_to_outcome_on_the_sm2_pass_boundary(
    quality: int, expected_outcome: str
) -> None:
    outcome, _ = grade_to_observation(quality)
    assert outcome == expected_outcome


def test_grade_confidence_measures_decisiveness_not_score() -> None:
    """A blackout is as decisive as a perfect recall; near-misses are not.

    Scoring confidence as ``quality / 5`` made a blackout a zero-evidence
    no-op, which is the inverse of what it should mean.
    """
    blackout = grade_to_observation(0)[1]
    near_miss = grade_to_observation(2)[1]
    barely_passed = grade_to_observation(3)[1]
    perfect = grade_to_observation(5)[1]

    assert blackout == pytest.approx(perfect)
    assert near_miss == pytest.approx(barely_passed)
    assert blackout > near_miss
    assert blackout > 0.0


def test_worse_failure_is_always_rescheduled_sooner() -> None:
    """The invariant SM-2 encodes and v1 inverted: the less you recalled, the
    sooner it must come back."""
    learned = prior(attempt_count=5, stability_days=5.0, last_interacted_at=NOW - timedelta(days=1))

    intervals = []
    for quality in (0, 1, 2):
        outcome, confidence = grade_to_observation(quality)
        result = evolve_state(learned, outcome=outcome, confidence=confidence, now=NOW)
        intervals.append((result.next_review_at - NOW).total_seconds())

    assert intervals == sorted(intervals)


def test_lapse_returns_a_matured_memory_to_relearning() -> None:
    """Scaling stability down alone would leave a 200-day memory ~90 days out."""
    matured = prior(
        mastery_probability=0.95,
        stability_days=200.0,
        attempt_count=20,
        last_interacted_at=NOW - timedelta(days=60),
    )
    outcome, confidence = grade_to_observation(0)

    result = evolve_state(matured, outcome=outcome, confidence=confidence, now=NOW)

    assert result.stability_days <= max(INITIAL_STABILITY_LAPSE)
    assert (result.next_review_at - NOW) <= timedelta(days=1)


def test_review_interval_equals_stability_at_the_retention_target() -> None:
    """Self-consistency of the curve: the scheduler must invert the same
    forgetting model the mastery decay uses, or intervals drift away from the
    retention the engine claims to target."""
    for stability in (1.0, 6.0, 21.0, 100.0):
        assert _retrievability(_interval_days(stability), stability) == pytest.approx(
            TARGET_RETENTION, abs=1e-6
        )


def test_first_answer_seeds_stability_from_its_grade() -> None:
    """v1 seeded every new concept at a flat 1.0 days, so a perfect first
    recall and a blackout produced the same next-review date."""
    perfect = evolve_state(prior(), *grade_to_observation(5), now=NOW)
    blackout = evolve_state(prior(), *grade_to_observation(0), now=NOW)

    assert perfect.stability_days >= min(INITIAL_STABILITY_RECALL)
    assert blackout.stability_days <= max(INITIAL_STABILITY_LAPSE)
    assert perfect.next_review_at > blackout.next_review_at


def test_consecutive_perfect_recalls_grow_intervals_past_the_floor() -> None:
    """The v1 regression this guards: perfect recalls stayed pinned to the
    6-hour floor because interval was stability * 0.105 while stability only
    grew ~1.1x per review."""
    state = LearnerStateSnapshot()
    now = NOW
    intervals = []
    for _ in range(5):
        state = evolve_state(state, *grade_to_observation(5), now=now)
        intervals.append((state.next_review_at - now).total_seconds() / 86_400)
        now = state.next_review_at

    assert intervals == sorted(intervals)
    assert intervals[0] >= 1.0
    assert intervals[-1] > 10.0


def test_recall_after_decay_strengthens_more_than_drilling_a_fresh_memory() -> None:
    """Spacing effect — the pedagogical reason to prefer FSRS over SM-2."""
    base = prior(
        mastery_probability=0.8,
        stability_days=10.0,
        difficulty=0.4,
        attempt_count=5,
        last_interacted_at=NOW,
    )
    outcome, confidence = grade_to_observation(4)

    on_schedule = evolve_state(base, outcome, confidence, NOW + timedelta(days=10))
    overdue = evolve_state(base, outcome, confidence, NOW + timedelta(days=40))

    assert overdue.stability_days > on_schedule.stability_days


@pytest.mark.parametrize(
    ("outcome", "confidence"),
    [("unknown", 0.5), ("correct", -0.1), ("incorrect", 1.1)],
)
def test_invalid_observation_is_rejected(outcome: str, confidence: float) -> None:
    with pytest.raises(ValueError):
        evolve_state(prior(), outcome=outcome, confidence=confidence, now=NOW)


def test_observation_requires_server_contract_event_id_and_bounded_concept() -> None:
    valid = ObservationInput(
        event_id="a" * 64,
        user_id=uuid4(),
        concept_id="concept:grammar.past_simple",
        outcome="incorrect",
        confidence=0.8,
        observed_at=NOW,
    )
    _validate_observation(valid)

    with pytest.raises(ValueError, match="SHA-256"):
        _validate_observation(replace(valid, event_id="client-controlled"))
    with pytest.raises(ValueError, match="1..255"):
        _validate_observation(replace(valid, concept_id="x" * 256))


@pytest.mark.asyncio
async def test_batch_read_rejects_unbounded_input_before_database_access() -> None:
    session = MagicMock()
    session.execute = AsyncMock()
    session.scalars = AsyncMock()

    with pytest.raises(TooManyConceptsError, match="at most 2"):
        await get_states_for_concepts(
            session,
            uuid4(),
            ["concept:a", "concept:b", "concept:c"],
            limit=2,
        )

    session.execute.assert_not_awaited()
    session.scalars.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_read_deduplicates_and_preserves_requested_order() -> None:
    first = SimpleNamespace(concept_id="concept:first")
    second = SimpleNamespace(concept_id="concept:second")
    scalar_rows = MagicMock()
    scalar_rows.all.return_value = [second, first]
    profile_row = SimpleNamespace(state_epoch=7, goal="career", interest="technology")
    execute_result = MagicMock()
    execute_result.first.return_value = profile_row
    execute_result.all.return_value = []
    session = MagicMock()
    session.execute = AsyncMock(return_value=execute_result)
    session.scalars = AsyncMock(return_value=scalar_rows)

    result = await get_states_for_concepts(
        session,
        uuid4(),
        ["concept:first", "concept:second", "concept:first", "concept:missing"],
    )

    assert result.state_epoch == 7
    assert result.states == (first, second)
    assert result.goal == "career"
    assert result.interest == "technology"
    assert session.execute.await_count == 2  # profile join + chat error counts
    session.scalars.assert_awaited_once()


@pytest.mark.asyncio
async def test_batch_read_defaults_epoch_and_preferences_when_user_has_no_profile_row() -> None:
    """A user who has never had a mastery event AND never set goal/interest
    still gets a valid response, not a crash — the LEFT OUTER JOIN must
    tolerate a missing LearnerStateProfile row."""
    execute_result = MagicMock()
    execute_result.first.return_value = None
    session = MagicMock()
    session.execute = AsyncMock(return_value=execute_result)
    session.scalars = AsyncMock()

    result = await get_states_for_concepts(session, uuid4(), [])

    assert result.state_epoch == 0
    assert result.goal is None
    assert result.interest is None
    assert result.states == ()


@pytest.mark.asyncio
async def test_batch_read_epoch_query_is_a_single_outer_join_not_two_selects() -> None:
    """Regression lock for the "exactly two bounded SELECTs" contract: the
    epoch/goal/interest lookup must be ONE joined query, not the epoch alone
    plus a second query for goal/interest bolted on by a caller."""
    execute_result = MagicMock()
    execute_result.first.return_value = SimpleNamespace(
        state_epoch=0, goal=None, interest=None
    )
    captured = []

    async def execute_spy(statement):
        captured.append(statement)
        return execute_result

    session = MagicMock()
    session.execute = execute_spy

    await get_states_for_concepts(session, uuid4(), [])

    assert len(captured) == 1
    sql = str(
        captured[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False}
        )
    )
    assert "LEFT OUTER JOIN learner_state_profiles" in sql
    assert "users.goal" in sql
    assert "users.interest" in sql


@pytest.mark.asyncio
async def test_get_due_concepts_for_user_queries_without_requiring_concept_ids() -> None:
    due_vocab = SimpleNamespace(concept_id="vocab:hotel")
    due_grammar = SimpleNamespace(concept_id="grammar:past_simple")
    scalar_rows = MagicMock()
    scalar_rows.all.return_value = [due_vocab, due_grammar]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=scalar_rows)

    result = await get_due_concepts_for_user(session, uuid4(), now=NOW, limit=10)

    assert result == [due_vocab, due_grammar]
    session.scalars.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_due_concepts_for_user_clamps_limit_to_batch_max() -> None:
    scalar_rows = MagicMock()
    scalar_rows.all.return_value = []
    session = MagicMock()
    session.scalars = AsyncMock(return_value=scalar_rows)

    await get_due_concepts_for_user(session, uuid4(), now=NOW, limit=99999)

    session.scalars.assert_awaited_once()
    executed_statement = session.scalars.await_args.args[0]
    compiled = executed_statement.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )
    assert "LIMIT 100" in str(compiled)


def observation(**overrides) -> ObservationInput:
    values = {
        "event_id": "a" * 64,
        "user_id": uuid4(),
        "concept_id": "concept:grammar.past_simple",
        "outcome": "correct",
        "confidence": 0.8,
        "observed_at": NOW,
    }
    values.update(overrides)
    return ObservationInput(**values)


@pytest.mark.asyncio
async def test_ingestion_uses_postgresql_idempotency_contract() -> None:
    returned = MagicMock()
    returned.all.return_value = ["a" * 64]
    session = MagicMock()
    session.bind.dialect.name = "postgresql"
    captured = []

    async def execute_scalars(statement):
        captured.append(statement)
        return returned

    session.scalars = AsyncMock(side_effect=execute_scalars)

    inserted = await ingest_observations(session, [observation()])

    assert inserted == {"a" * 64}
    sql = str(
        captured[0].compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": False},
        )
    )
    assert "ON CONFLICT (event_id) DO NOTHING" in sql
    assert "RETURNING learner_observation_events.event_id" in sql
    # The service deliberately leaves commit/rollback ownership to its caller.
    assert not hasattr(session, "commit") or session.commit.call_count == 0


@pytest.mark.asyncio
async def test_ingestion_rejects_oversized_batch_before_database_access() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()

    with pytest.raises(ValueError, match="at most 1"):
        await ingest_observations(
            session,
            [observation(), observation(event_id="b" * 64)],
            limit=1,
        )

    session.scalars.assert_not_awaited()


@pytest.mark.asyncio
async def test_apply_atomically_updates_state_epoch_and_event() -> None:
    user_id = uuid4()
    event = SimpleNamespace(
        user_id=user_id,
        concept_id="concept:grammar.past_simple",
        source="lesson",
        outcome="correct",
        confidence=0.9,
        observed_at=NOW - timedelta(hours=1),
        status="processing",
        applied_at=None,
        claimed_at=NOW - timedelta(seconds=1),
        last_error_code="transient",
        question_format=None,
    )
    state = SimpleNamespace(
        mastery_probability=0.5,
        stability_days=3.0,
        difficulty=0.5,
        attempt_count=0,
        correct_count=0,
        error_count=0,
        last_interacted_at=NOW - timedelta(days=1),
        next_review_at=None,
        state_version=1,
        algorithm_version="bkt-fsrs-v1",
        updated_at=NOW - timedelta(days=1),
    )
    profile = SimpleNamespace(state_epoch=11, updated_at=NOW - timedelta(days=1))
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[event, state, profile])
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    applied = await apply_observation_event(session, uuid4(), now=NOW)

    assert applied is True
    assert state.attempt_count == 1
    assert state.correct_count == 1
    assert state.state_version == 2
    assert state.updated_at == NOW
    assert profile.state_epoch == 12
    assert profile.updated_at == NOW
    assert event.status == "applied"
    assert event.applied_at == NOW
    assert event.claimed_at is None
    assert event.last_error_code is None
    assert session.execute.await_count == 2
    session.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_bump_learner_state_epoch_increments_existing_profile() -> None:
    """Non-mastery personalization changes (e.g. onboarding goal/interest)
    reuse this same epoch so their dependent cache entries invalidate too."""
    user_id = uuid4()
    profile = SimpleNamespace(state_epoch=3, updated_at=NOW - timedelta(days=1))
    session = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=profile)

    await bump_learner_state_epoch(session, user_id, NOW)

    assert profile.state_epoch == 4
    assert profile.updated_at == NOW
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_bump_learner_state_epoch_upsert_has_correct_conflict_target() -> None:
    """Cold-start regression lock: a user with NO prior LearnerStateProfile
    row (never had a mastery event, first-ever goal/interest update) must
    still get a row created by the upsert before the following SELECT can
    find and increment it. Mocking session.scalar to return a canned
    profile (as the test above does) can't distinguish "row already
    existed" from "row was just created" — this asserts the INSERT
    statement's shape instead, since that's what actually guarantees the
    row exists either way."""
    user_id = uuid4()
    captured = []

    async def execute_spy(statement):
        captured.append(statement)

    session = MagicMock()
    session.execute = execute_spy
    session.scalar = AsyncMock(
        return_value=SimpleNamespace(state_epoch=0, updated_at=NOW)
    )

    await bump_learner_state_epoch(session, user_id, NOW)

    assert len(captured) == 1
    sql = str(
        captured[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False}
        )
    )
    assert "INSERT INTO learner_state_profiles" in sql
    assert "ON CONFLICT (user_id) DO NOTHING" in sql


@pytest.mark.asyncio
async def test_apply_is_noop_when_event_was_already_applied() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=SimpleNamespace(status="applied"))
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    applied = await apply_observation_event(session, uuid4(), now=NOW)

    assert applied is False
    session.execute.assert_not_awaited()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_read_resolves_kg_ids_to_the_stored_short_form() -> None:
    vocab = SimpleNamespace(concept_id="vocab:negotiate")
    grammar = SimpleNamespace(concept_id="grammar:past_simple")
    scalar_rows = MagicMock()
    scalar_rows.all.return_value = [grammar, vocab]
    execute_result = MagicMock()
    execute_result.first.return_value = SimpleNamespace(state_epoch=3, goal=None, interest=None)
    session = MagicMock()
    session.execute = AsyncMock(return_value=execute_result)
    session.scalars = AsyncMock(return_value=scalar_rows)

    result = await get_states_for_concepts(
        session,
        uuid4(),
        ["concept:vocab.word.negotiate", "concept:grammar.past_simple", "concept:grammar.missing"],
    )

    assert result.states == (vocab, grammar)
    assert result.requested_ids == ("concept:vocab.word.negotiate", "concept:grammar.past_simple")


@pytest.mark.asyncio
async def test_ingestion_stores_kg_ids_in_the_short_form() -> None:
    returned = MagicMock()
    returned.all.return_value = ["a" * 64]
    session = MagicMock()
    session.bind.dialect.name = "postgresql"
    captured = []

    async def execute_scalars(statement):
        captured.append(statement)
        return returned

    session.scalars = AsyncMock(side_effect=execute_scalars)

    await ingest_observations(session, [observation(concept_id="concept:grammar.past_simple")])

    params = captured[0].compile(dialect=postgresql.dialect()).params
    assert "grammar:past_simple" in params.values()
    assert "concept:grammar.past_simple" not in params.values()


@pytest.mark.asyncio
async def test_a_skill_anchor_is_applied_without_a_concept_row() -> None:
    """`skill:writing` carries a chat turn's skill score; scheduling it put a skill in the review queue."""
    event = SimpleNamespace(
        user_id=uuid4(),
        concept_id="skill:writing",
        source="chat",
        outcome="correct",
        confidence=0.6,
        observed_at=NOW,
        status="pending",
        applied_at=None,
        claimed_at=NOW,
        last_error_code="transient",
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=event)
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    assert await apply_observation_event(session, uuid4(), now=NOW) is True

    session.execute.assert_not_awaited()
    assert event.status == "applied"
    assert event.applied_at == NOW
    assert event.claimed_at is None
    assert event.last_error_code is None


@pytest.mark.asyncio
async def test_due_concepts_leave_out_study_and_skill_rows() -> None:
    scalar_rows = MagicMock()
    scalar_rows.all.return_value = []
    session = MagicMock()
    session.scalars = AsyncMock(return_value=scalar_rows)

    await get_due_concepts_for_user(session, uuid4(), now=NOW)

    sql = str(
        session.scalars.await_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "concept_id NOT LIKE 'eval:'" in sql
    assert "concept_id NOT LIKE 'skill:'" in sql


def test_a_self_graded_easy_is_weaker_evidence_than_a_typed_answer() -> None:
    from app.services.learner_state import FORMAT_CONFIDENCE

    assert FORMAT_CONFIDENCE["self_grade"] < FORMAT_CONFIDENCE["fill_blank"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("question_format", "mastery_moves"), [("self_grade", False), ("fill_blank", True), (None, True)])
async def test_apply_keeps_mastery_for_a_self_graded_event(question_format: str | None, mastery_moves: bool) -> None:
    event = SimpleNamespace(
        user_id=uuid4(), concept_id="vocab:apple", source="review", outcome="correct", confidence=0.6,
        observed_at=NOW, status="pending", applied_at=None, claimed_at=None, last_error_code=None,
        question_format=question_format,
    )
    state = SimpleNamespace(
        mastery_probability=0.5, stability_days=3.0, difficulty=0.5, attempt_count=1,
        correct_count=1, error_count=0, last_interacted_at=NOW - timedelta(days=3),
        next_review_at=None, state_version=2, algorithm_version=ALGORITHM_VERSION, updated_at=None,
    )
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[event, state, SimpleNamespace(state_epoch=0, updated_at=None)])
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    await apply_observation_event(session, uuid4(), now=NOW)

    assert (state.mastery_probability != 0.5) is mastery_moves
    assert state.attempt_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("concept_id", "expected"),
    [("eval:grammar:past_simple", "delta-fsrs-v3"), ("grammar:past_simple", ALGORITHM_VERSION)],
)
async def test_apply_picks_the_algorithm_by_concept(concept_id: str, expected: str) -> None:
    event = SimpleNamespace(
        user_id=uuid4(), concept_id=concept_id, source="lesson", outcome="correct", confidence=0.9,
        observed_at=NOW, status="pending", applied_at=None, claimed_at=None, last_error_code=None,
        question_format=None,
    )
    state = SimpleNamespace(
        mastery_probability=0.5, stability_days=3.0, difficulty=0.5, attempt_count=1,
        correct_count=1, error_count=0, last_interacted_at=NOW - timedelta(days=3),
        next_review_at=None, state_version=2, algorithm_version="delta-fsrs-v3", updated_at=None,
    )
    profile = SimpleNamespace(state_epoch=0, updated_at=None)
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[event, state, profile])
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    await apply_observation_event(session, uuid4(), now=NOW)

    assert state.algorithm_version == expected


def test_translation_format_is_a_known_full_confidence_format() -> None:
    assert FORMAT_CONFIDENCE["translation"] == 1.0



@pytest.mark.asyncio
async def test_apply_marks_a_chat_event_applied_without_touching_state_or_epoch() -> None:
    event = SimpleNamespace(
        user_id=uuid4(), concept_id="grammar:past_simple", source="chat", outcome="incorrect",
        confidence=0.8, observed_at=NOW, status="retry", applied_at=None,
        claimed_at=NOW, last_error_code="x",
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=event)
    session.execute = AsyncMock()
    session.flush = AsyncMock()

    assert await apply_observation_event(session, uuid4(), now=NOW) is True

    assert event.status == "applied" and event.applied_at == NOW
    session.execute.assert_not_awaited()
    assert session.scalar.await_count == 1
