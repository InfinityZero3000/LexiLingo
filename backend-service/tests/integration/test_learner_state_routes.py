"""Security and validation contracts for internal learner-state routes."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import settings
from app.routes import learner_state as learner_state_routes
from app.routes.learner_state import require_learner_state_service
from app.schemas.learner_state import (
    MAX_PAYLOAD_BYTES,
    LearnerObservationBatchRequest,
    LearnerObservationRequest,
    LearnerStateBatchGetRequest,
)


@pytest.mark.asyncio
async def test_internal_auth_accepts_current_and_previous_rotating_tokens(monkeypatch) -> None:
    monkeypatch.setattr(settings, "LEARNER_STATE_ENABLED", True)
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN", "current-secret")
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS", "previous-secret")
    monkeypatch.setattr(
        settings,
        "LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT",
        datetime.now(UTC) + timedelta(hours=1),
    )
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_AUDIENCE", "lexilingo-backend")

    assert await require_learner_state_service("current-secret", "lexilingo-backend") == "ai-service"
    assert await require_learner_state_service("previous-secret", "lexilingo-backend") == "ai-service"


@pytest.mark.asyncio
async def test_internal_auth_hides_disabled_route_and_rejects_wrong_identity(monkeypatch) -> None:
    monkeypatch.setattr(settings, "LEARNER_STATE_ENABLED", False)
    with pytest.raises(HTTPException) as disabled:
        await require_learner_state_service("token", "lexilingo-backend")
    assert disabled.value.status_code == 404

    monkeypatch.setattr(settings, "LEARNER_STATE_ENABLED", True)
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN", "token")
    with pytest.raises(HTTPException) as rejected:
        await require_learner_state_service("wrong", "wrong-audience")
    assert rejected.value.status_code == 401
    assert rejected.value.detail == "invalid service identity"


@pytest.mark.asyncio
async def test_internal_auth_rejects_missing_token_even_with_valid_audience(monkeypatch) -> None:
    monkeypatch.setattr(settings, "LEARNER_STATE_ENABLED", True)
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN", "current-secret")
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS", "previous-secret")
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_AUDIENCE", "lexilingo-backend")

    with pytest.raises(HTTPException) as rejected:
        await require_learner_state_service("", "lexilingo-backend")

    assert rejected.value.status_code == 401
    assert rejected.value.detail == "invalid service identity"


def test_batch_contract_deduplicates_and_bounds_concept_ids() -> None:
    request = LearnerStateBatchGetRequest(
        user_id=uuid4(), concept_ids=["concept:a", "concept:a", "concept:b"]
    )
    assert request.concept_ids == ["concept:a", "concept:b"]

    with pytest.raises(ValidationError):
        LearnerStateBatchGetRequest(user_id=uuid4(), concept_ids=[f"c:{i}" for i in range(101)])


def test_observation_rejects_future_clock_skew_and_oversized_payload() -> None:
    base = {
        "event_id": "a" * 64,
        "user_id": uuid4(),
        "concept_id": "concept:a",
        "outcome": "correct",
        "confidence": 0.8,
    }
    with pytest.raises(ValidationError, match="too far in the future"):
        LearnerObservationRequest(
            **base, observed_at=datetime.now(UTC) + timedelta(minutes=6)
        )
    with pytest.raises(ValidationError, match="payload exceeds"):
        LearnerObservationRequest(
            **base,
            observed_at=datetime.now(UTC),
            payload={"text": "x" * (MAX_PAYLOAD_BYTES + 1)},
        )


def _observation(event_id: str) -> LearnerObservationRequest:
    return LearnerObservationRequest(
        event_id=event_id,
        user_id=uuid4(),
        concept_id="concept:a",
        outcome="correct",
        confidence=0.8,
        observed_at=datetime.now(UTC),
    )


def test_observation_batch_is_bounded() -> None:
    with pytest.raises(ValidationError):
        LearnerObservationBatchRequest(
            observations=[_observation(f"{index:064x}") for index in range(101)]
        )


@pytest.mark.asyncio
async def test_batch_get_adapts_repository_result_to_wire_response(monkeypatch) -> None:
    user_id = uuid4()
    state = SimpleNamespace(
        concept_id="concept:a",
        mastery_probability=0.75,
        stability_days=3.0,
        difficulty=0.4,
        attempt_count=4,
        correct_count=3,
        error_count=1,
        last_interacted_at=None,
        next_review_at=None,
        state_version=2,
        algorithm_version="bkt-fsrs-v1",
    )
    repository = AsyncMock(
        return_value=SimpleNamespace(
            state_epoch=7, states=[state], goal=None, interest=None,
            requested_ids=["concept:a"], chat_errors={},
        )
    )
    monkeypatch.setattr(learner_state_routes, "get_states_for_concepts", repository)

    response = await learner_state_routes.batch_get_learner_state(
        LearnerStateBatchGetRequest(
            user_id=user_id, concept_ids=["concept:a", "concept:a"]
        ),
        _caller="ai-service",
        db=AsyncMock(),
    )

    repository.assert_awaited_once_with(repository.call_args.args[0], user_id, ["concept:a"])
    assert response.state_epoch == 7
    assert [item.concept_id for item in response.states] == ["concept:a"]
    assert response.goal is None
    assert response.interest is None


@pytest.mark.asyncio
async def test_batch_get_includes_onboarding_goal_and_interest(monkeypatch) -> None:
    """Goal/interest ride the same low-latency pull ai-service already uses
    for mastery epochs — get_states_for_concepts now joins them in with the
    epoch query itself (see its docstring),
    so this route makes no separate query for them."""
    user_id = uuid4()
    repository = AsyncMock(
        return_value=SimpleNamespace(
            state_epoch=1, states=[], goal="career", interest="technology", chat_errors={},
            requested_ids=[],
        )
    )
    monkeypatch.setattr(learner_state_routes, "get_states_for_concepts", repository)

    response = await learner_state_routes.batch_get_learner_state(
        LearnerStateBatchGetRequest(user_id=user_id, concept_ids=[]),
        _caller="ai-service",
        db=AsyncMock(),
    )

    assert response.goal == "career"
    assert response.interest == "technology"


@pytest.mark.asyncio
async def test_observation_ingestion_commits_before_ack_and_reports_duplicates(monkeypatch) -> None:
    first = "1" * 64
    duplicate = "2" * 64
    events: list[str] = []

    async def ingest(_db, observations):
        events.append("ingest")
        assert {item.event_id for item in observations} == {first, duplicate}
        return {first}

    db = AsyncMock()

    async def commit():
        events.append("commit")

    db.commit.side_effect = commit
    monkeypatch.setattr(learner_state_routes, "ingest_observations", ingest)
    request = LearnerObservationBatchRequest(
        observations=[_observation(first), _observation(duplicate)]
    )

    response = await learner_state_routes.ingest_learner_observation_batch(
        request, _caller="ai-service", db=db
    )
    events.append("ack")

    assert events == ["ingest", "commit", "ack"]
    assert response.accepted_event_ids == [first]
    assert response.duplicate_event_ids == [duplicate]


@pytest.mark.asyncio
async def test_statement_timeout_is_bounded_and_set_locally(monkeypatch) -> None:
    bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    db = AsyncMock()
    db.bind = bind
    monkeypatch.setattr(settings, "LEARNER_STATE_STATEMENT_TIMEOUT_MS", 99_999)

    await learner_state_routes._set_learner_statement_timeout(db)

    statement = db.execute.await_args.args[0]
    assert str(statement) == "SET LOCAL statement_timeout = 5000"


@pytest.mark.asyncio
async def test_batch_get_answers_under_the_id_the_caller_asked_for(monkeypatch) -> None:
    """Rows are stored as vocab:x; ai-service asks with the KG id."""
    state = SimpleNamespace(
        concept_id="vocab:negotiate", mastery_probability=0.3, stability_days=2.0,
        difficulty=0.5, attempt_count=3, correct_count=1, error_count=2,
        last_interacted_at=None, next_review_at=None, state_version=1,
        algorithm_version="delta-fsrs-v3",
    )
    repository = AsyncMock(
        return_value=SimpleNamespace(
            state_epoch=2, states=[state], goal=None, interest=None,
            requested_ids=["concept:vocab.word.negotiate"], chat_errors={},
        )
    )
    monkeypatch.setattr(learner_state_routes, "get_states_for_concepts", repository)

    response = await learner_state_routes.batch_get_learner_state(
        LearnerStateBatchGetRequest(
            user_id=uuid4(), concept_ids=["concept:vocab.word.negotiate"]
        ),
        _caller="ai-service",
        db=AsyncMock(),
    )

    assert [item.concept_id for item in response.states] == ["concept:vocab.word.negotiate"]
    assert response.states[0].mastery_probability == 0.3


@pytest.mark.asyncio
async def test_every_row_through_the_internal_route_is_sourced_chat_whatever_the_payload_says(monkeypatch) -> None:
    seen: list = []

    async def ingest(_db, observations):
        seen.extend(observations)
        return set()

    monkeypatch.setattr(learner_state_routes, "ingest_observations", ingest)
    monkeypatch.setattr(learner_state_routes, "_record_turn_skill_evidence", AsyncMock())
    plain = _observation("1" * 64)
    tagged = _observation("2" * 64).model_copy(update={"payload": {"source": "vocab_review"}})
    request = LearnerObservationBatchRequest(observations=[plain, tagged])

    await learner_state_routes.ingest_learner_observation_batch(
        request, _caller="ai-service", db=AsyncMock()
    )

    assert [item.source for item in seen] == ["chat", "chat"]
