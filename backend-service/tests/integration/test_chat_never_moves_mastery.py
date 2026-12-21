"""Chat is evidence for the struggling hint, never for mastery or the schedule."""

import importlib
from unittest.mock import patch
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import (
    LearnerConceptState,
    LearnerObservationEvent,
    LearnerStateProfile,
)
from app.models.proficiency import ExerciseAttempt
from app.routes import learner_state as routes
from app.schemas.learner_state import (
    LearnerObservationBatchRequest,
    LearnerObservationRequest,
    LearnerStateBatchGetRequest,
)
from app.services.learner_state import (
    CHAT_ERROR_WINDOW_DAYS,
    CHAT_SOURCE,
    apply_observation_event,
    get_due_concepts_for_user,
    get_states_for_concepts,
    ingest_observations,
    ObservationInput,
    record_concept_observation,
)


def _obs(user_id, n: int, concept: str, *, outcome="incorrect", age_days=0.0, source=CHAT_SOURCE, payload=None):
    return ObservationInput(
        event_id=f"{n:064x}",
        user_id=user_id,
        concept_id=concept,
        outcome=outcome,
        confidence=0.8,
        observed_at=datetime.now(UTC) - timedelta(days=age_days),
        payload=payload,
        source=source,
    )


async def _apply_all(db: AsyncSession, user_id) -> None:
    ids = (
        await db.scalars(
            select(LearnerObservationEvent.id).where(LearnerObservationEvent.user_id == user_id)
        )
    ).all()
    for event_db_id in ids:
        await apply_observation_event(db, event_db_id, now=datetime.now(UTC))
    await db.commit()


async def _states(db: AsyncSession, user_id) -> list[LearnerConceptState]:
    return list(
        (await db.scalars(select(LearnerConceptState).where(LearnerConceptState.user_id == user_id))).all()
    )


@pytest.mark.asyncio
async def test_applying_a_chat_event_creates_no_state_and_no_epoch_bump(db_session, test_user):
    await ingest_observations(db_session, [_obs(test_user.id, 1, "grammar:past_simple")])
    await db_session.commit()
    await _apply_all(db_session, test_user.id)

    assert await _states(db_session, test_user.id) == []
    assert await db_session.get(LearnerStateProfile, test_user.id) is None
    event = await db_session.scalar(select(LearnerObservationEvent))
    assert event.status == "applied"


@pytest.mark.asyncio
async def test_chat_event_leaves_an_existing_state_untouched(db_session, test_user):
    state = await record_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:past_simple",
        outcome="correct", confidence=0.9, source="lesson",
    )
    await db_session.commit()
    before = (state.mastery_probability, state.attempt_count, state.next_review_at, state.state_version)
    epoch = (await db_session.get(LearnerStateProfile, test_user.id)).state_epoch

    await ingest_observations(db_session, [_obs(test_user.id, 2, "grammar:past_simple")])
    await db_session.commit()
    await _apply_all(db_session, test_user.id)
    await db_session.refresh(state)

    assert (state.mastery_probability, state.attempt_count, state.next_review_at, state.state_version) == before
    assert (await db_session.get(LearnerStateProfile, test_user.id)).state_epoch == epoch


@pytest.mark.asyncio
async def test_graded_observation_still_evolves_the_state(db_session, test_user):
    state = await record_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:past_simple",
        outcome="incorrect", confidence=0.9, source="lesson",
    )
    assert state is not None and state.attempt_count == 1 and state.error_count == 1
    assert (await db_session.get(LearnerStateProfile, test_user.id)).state_epoch == 1


@pytest.mark.asyncio
async def test_chat_source_through_record_concept_observation_creates_nothing(db_session, test_user):
    state = await record_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:past_simple",
        outcome="incorrect", confidence=0.9, source=CHAT_SOURCE,
    )
    assert state is None
    assert await _states(db_session, test_user.id) == []


@pytest.mark.asyncio
async def test_eval_concepts_are_unaffected_by_the_chat_rule(db_session, test_user):
    state = await record_concept_observation(
        db_session, user_id=test_user.id, concept_id="eval:grammar:x",
        outcome="correct", confidence=0.9, source="learning_eval",
    )
    assert state is not None and state.attempt_count == 1
    await ingest_observations(db_session, [_obs(test_user.id, 3, "eval:grammar:x")])
    await db_session.commit()
    await _apply_all(db_session, test_user.id)
    await db_session.refresh(state)
    assert state.attempt_count == 1


@pytest.mark.asyncio
async def test_route_stores_source_chat_even_when_the_payload_claims_lesson(db_session, test_user):
    request = LearnerObservationBatchRequest(
        observations=[
            LearnerObservationRequest(
                event_id=f"{4:064x}", user_id=test_user.id, concept_id="grammar:past_simple",
                outcome="incorrect", confidence=0.8, observed_at=datetime.now(UTC),
                payload={"source": "lesson", "error_count": 1},
            )
        ]
    )
    await routes.ingest_learner_observation_batch(request, _caller="ai-service", db=db_session)
    event = await db_session.scalar(select(LearnerObservationEvent))
    assert event.source == "chat"


@pytest.mark.asyncio
async def test_skill_anchor_scores_once_when_the_same_batch_is_posted_twice(db_session, test_user):
    request = LearnerObservationBatchRequest(
        observations=[
            LearnerObservationRequest(
                event_id=f"{5:064x}", user_id=test_user.id, concept_id="skill:writing",
                outcome="correct", confidence=0.6, observed_at=datetime.now(UTC),
                payload={"error_count": 0, "skill": "writing", "score": 100.0},
            )
        ]
    )
    from app.services import exercise_evidence as proficiency

    # The skill pass swallows its own errors, so count the call, not its side effects.
    with patch.object(proficiency, "record_exercise_results_for_user", autospec=True) as record:
        first = await routes.ingest_learner_observation_batch(request, _caller="ai-service", db=db_session)
        second = await routes.ingest_learner_observation_batch(request, _caller="ai-service", db=db_session)
    assert first.accepted_event_ids and second.duplicate_event_ids
    assert record.await_count == 1
    assert record.await_args.args[2][0].exercise_type == "conversation_turn"


@pytest.mark.asyncio
async def test_batch_get_returns_chat_errors_under_the_requested_kg_id(db_session, test_user):
    await ingest_observations(
        db_session,
        [
            _obs(test_user.id, 10, "concept:vocab.word.negotiate", age_days=1),
            _obs(test_user.id, 11, "vocab:negotiate", age_days=3),
        ],
    )
    await db_session.commit()

    result = await get_states_for_concepts(
        db_session, test_user.id, ["concept:vocab.word.negotiate", "grammar:other"]
    )

    assert result.states == ()
    assert set(result.chat_errors) == {"concept:vocab.word.negotiate"}
    summary = result.chat_errors["concept:vocab.word.negotiate"]
    assert summary["count_14d"] == 2
    assert abs((datetime.now(UTC) - summary["last_error_at"]) - timedelta(days=1)) < timedelta(minutes=5)


@pytest.mark.asyncio
async def test_batch_get_ignores_old_correct_other_source_and_other_user_events(db_session, test_user):
    await ingest_observations(
        db_session,
        [
            _obs(test_user.id, 20, "grammar:a", age_days=CHAT_ERROR_WINDOW_DAYS + 1),
            _obs(test_user.id, 21, "grammar:a", outcome="correct"),
            _obs(test_user.id, 22, "grammar:a", source="lesson"),
            _obs(test_user.id, 23, "grammar:a", age_days=2),
        ],
    )
    await db_session.commit()

    result = await get_states_for_concepts(db_session, test_user.id, ["grammar:a"])
    assert result.chat_errors["grammar:a"]["count_14d"] == 1

    other = await get_states_for_concepts(db_session, uuid4(), ["grammar:a"])
    assert other.chat_errors == {}


@pytest.mark.asyncio
async def test_batch_get_counts_events_in_any_status(db_session, test_user):
    await ingest_observations(db_session, [_obs(test_user.id, 30, "grammar:b"), _obs(test_user.id, 31, "grammar:b")])
    await db_session.commit()
    first = await db_session.scalar(
        select(LearnerObservationEvent).where(LearnerObservationEvent.event_id == f"{30:064x}")
    )
    await apply_observation_event(db_session, first.id, now=datetime.now(UTC))
    await db_session.commit()

    result = await get_states_for_concepts(db_session, test_user.id, ["grammar:b"])
    assert result.chat_errors["grammar:b"]["count_14d"] == 2


@pytest.mark.asyncio
async def test_batch_get_route_serialises_chat_errors(db_session, test_user):
    await ingest_observations(db_session, [_obs(test_user.id, 40, "grammar:c")])
    await db_session.commit()
    response = await routes.batch_get_learner_state(
        LearnerStateBatchGetRequest(user_id=test_user.id, concept_ids=["grammar:c"]),
        _caller="ai-service",
        db=db_session,
    )
    assert response.states == []
    assert response.chat_errors["grammar:c"].count_14d == 1


@pytest.mark.asyncio
async def test_chat_only_concepts_never_show_in_due_list(db_session, test_user):
    await ingest_observations(db_session, [_obs(test_user.id, 50, "grammar:d")])
    await db_session.commit()
    await _apply_all(db_session, test_user.id)
    assert await get_due_concepts_for_user(db_session, test_user.id, now=datetime.now(UTC) + timedelta(days=30)) == []


@pytest.mark.asyncio
async def test_cleanup_script_dry_run_reports_and_write_deletes_only_chat_only_rows(db_session, test_user):
    cleanup = importlib.import_module("scripts.cleanup_chat_only_concept_states")
    now = datetime.now(UTC)

    def state(concept: str, attempts: int) -> LearnerConceptState:
        return LearnerConceptState(
            user_id=test_user.id, concept_id=concept, attempt_count=attempts,
            mastery_probability=0.2, last_interacted_at=now,
        )

    db_session.add_all([state("grammar:chatonly", 2), state("grammar:mixed", 3), state("grammar:lesson", 1)])
    await db_session.flush()
    events = [
        ("grammar:chatonly", CHAT_SOURCE, 60), ("grammar:chatonly", CHAT_SOURCE, 61),
        ("grammar:mixed", CHAT_SOURCE, 62), ("grammar:mixed", CHAT_SOURCE, 63), ("grammar:mixed", "lesson", 64),
        ("grammar:lesson", "lesson", 65),
    ]
    for concept, source, n in events:
        db_session.add(
            LearnerObservationEvent(
                event_id=f"{n:064x}", user_id=test_user.id, concept_id=concept, outcome="incorrect",
                confidence=0.5, observed_at=now, source=source, status="applied", applied_at=now,
            )
        )
    await db_session.commit()

    plan = await cleanup.plan_cleanup(db_session)
    assert [row[2] for row in plan.chat_only] == ["grammar:chatonly"]
    assert [(row[2], row[3], row[4], row[5]) for row in plan.mixed] == [("grammar:mixed", 3, 2, 1)]
    assert len(await _states(db_session, test_user.id)) == 3

    assert await cleanup.delete_chat_only(db_session, plan) == 1
    await db_session.commit()
    assert sorted(s.concept_id for s in await _states(db_session, test_user.id)) == ["grammar:lesson", "grammar:mixed"]
    profile = await db_session.scalar(select(LearnerStateProfile).where(LearnerStateProfile.user_id == test_user.id))
    assert profile is not None and profile.state_epoch >= 1
