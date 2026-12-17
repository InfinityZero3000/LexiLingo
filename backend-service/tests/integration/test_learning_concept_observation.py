"""Integration test: lesson exercises with concept_id feed learner_concept_state."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import LearnerConceptState, LearnerObservationEvent
from app.routes.learning import _emit_concept_observation


@pytest.mark.asyncio
async def test_emit_concept_observation_creates_learner_concept_state(
    db_session: AsyncSession, test_user
):
    await _emit_concept_observation(
        db_session,
        user_id=test_user.id,
        concept_id="grammar:past_simple",
        is_correct=True,
    )
    await db_session.commit()

    state = await db_session.scalar(
        select(LearnerConceptState).where(
            LearnerConceptState.user_id == test_user.id,
            LearnerConceptState.concept_id == "grammar:past_simple",
        )
    )
    assert state is not None
    assert state.attempt_count == 1
    assert state.correct_count == 1

    event = await db_session.scalar(
        select(LearnerObservationEvent).where(
            LearnerObservationEvent.user_id == test_user.id,
            LearnerObservationEvent.concept_id == "grammar:past_simple",
        )
    )
    assert event is not None
    assert event.status == "applied"


@pytest.mark.asyncio
async def test_emit_concept_observation_accumulates_across_calls(
    db_session: AsyncSession, test_user
):
    await _emit_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:present_perfect", is_correct=False
    )
    await db_session.commit()
    await _emit_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:present_perfect", is_correct=True
    )
    await db_session.commit()

    states = (
        await db_session.scalars(
            select(LearnerConceptState).where(
                LearnerConceptState.user_id == test_user.id,
                LearnerConceptState.concept_id == "grammar:present_perfect",
            )
        )
    ).all()
    assert len(states) == 1
    assert states[0].attempt_count == 2
    assert states[0].correct_count == 1
    assert states[0].error_count == 1


@pytest.mark.asyncio
async def test_emit_concept_observation_swallows_failure_without_aborting_session(
    db_session: AsyncSession, test_user, monkeypatch
):
    async def _boom(*args, **kwargs):
        raise RuntimeError("simulated failure")

    import app.routes.learning as learning_module

    monkeypatch.setattr(learning_module, "record_concept_observation", _boom)

    # Must not raise, and the session must stay usable afterward (savepoint
    # isolation) — proven by successfully committing unrelated work next.
    await _emit_concept_observation(
        db_session, user_id=test_user.id, concept_id="grammar:broken", is_correct=True
    )
    test_user.display_name = "still usable after failure"
    await db_session.commit()

    state = await db_session.scalar(
        select(LearnerConceptState).where(
            LearnerConceptState.user_id == test_user.id,
            LearnerConceptState.concept_id == "grammar:broken",
        )
    )
    assert state is None


@pytest.mark.asyncio
async def test_record_concept_observation_persists_source_and_normalised_format(
    db_session: AsyncSession, test_user
):
    from app.services.learner_state import record_concept_observation

    await record_concept_observation(
        db_session,
        user_id=test_user.id,
        concept_id="vocab:apple",
        outcome="correct",
        confidence=1.0,
        source="vocab_review",
        question_format="  Self_Grade ",
    )
    await db_session.commit()

    event = await db_session.scalar(
        select(LearnerObservationEvent).where(LearnerObservationEvent.user_id == test_user.id)
    )
    assert (event.source, event.question_format) == ("vocab_review", "self_grade")
    assert event.payload == {"source": "vocab_review"}
    assert event.confidence == pytest.approx(0.6)


@pytest.mark.asyncio
async def test_ingest_falls_back_to_payload_source_and_bounds_the_labels(
    db_session: AsyncSession, test_user
):
    from app.services.learner_state import ObservationInput, ingest_observations

    now = datetime.now(UTC)
    base = {"user_id": test_user.id, "concept_id": "vocab:pear", "outcome": "correct",
            "confidence": 1.0, "observed_at": now}
    await ingest_observations(db_session, [
        ObservationInput(event_id="a" * 64, source="Game", question_format="  Fill_Blank ", **base),
        ObservationInput(event_id="b" * 64, payload={"source": "chat"}, question_format=" ", **base),
        ObservationInput(event_id="c" * 64, source="x" * 80, **base),
        ObservationInput(event_id="d" * 64, **base),
    ])
    await db_session.commit()

    rows = {
        e.event_id[0]: (e.source, e.question_format)
        for e in (await db_session.scalars(select(LearnerObservationEvent))).all()
    }
    assert rows == {
        "a": ("game", "fill_blank"),
        "b": ("chat", None),
        "c": ("x" * 40, None),
        "d": (None, None),
    }
