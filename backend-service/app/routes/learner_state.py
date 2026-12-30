"""Private service-to-service learner-state routes."""

import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.services.learner_state_outbox import wake_learner_state_outbox_worker
from app.schemas.learner_state import (
    LearnerConceptStateResponse,
    LearnerObservationBatchRequest,
    LearnerObservationBatchResponse,
    LearnerStateBatchGetRequest,
    LearnerStateBatchGetResponse,
)
from app.services.learner_state import (
    CHAT_SOURCE,
    ObservationInput,
    get_states_for_concepts,
    ingest_observations,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/internal/learner-state", tags=["Internal Learner State"])


async def _set_learner_statement_timeout(db: AsyncSession) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        timeout_ms = max(10, min(settings.LEARNER_STATE_STATEMENT_TIMEOUT_MS, 5000))
        await db.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))


async def _record_turn_skill_evidence(
    db: AsyncSession,
    observations: list[ObservationInput],
    inserted: set[str],
) -> None:
    """Count a conversation turn as daily activity.

    ai-service marks one observation per turn with a `skill` payload. The score
    is the model's own, so the turn is activity only: `conversation_turn` is not
    objective evidence and moves no skill score.

    Only observations this call actually inserted are counted, so the spool's
    at-least-once delivery cannot score the same turn twice — the event_id
    uniqueness that already protects the concept state protects this too.

    Best-effort: the observations are committed by now and the caller's ACK
    must not be withheld because the skill pass had a problem.
    """
    from app.models.user import User
    from app.services.exercise_evidence import record_exercise_results_best_effort
    from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType

    scored = [
        item
        for item in observations
        if item.event_id in inserted and (item.payload or {}).get("skill")
    ]
    if not scored:
        return

    valid_levels = {level.value for level in ProficiencyLevel}

    for item in scored:
        payload = item.payload or {}
        try:
            skill = SkillType(str(payload["skill"]).strip().lower())
        except ValueError:
            logger.warning("Unknown skill in observation payload: %r", payload.get("skill"))
            continue

        user = await db.get(User, item.user_id)
        if user is None:
            continue

        level = str(payload.get("difficulty_level") or "").strip().upper()
        if level not in valid_levels:
            level = user.level if user.level in valid_levels else ProficiencyLevel.B1.value

        try:
            result = ExerciseResult(
                exercise_type="conversation_turn",
                skill=skill,
                difficulty_level=ProficiencyLevel(level),
                # An error-free turn is the "correct" case; the
                # observation's own outcome says the same thing.
                is_correct=item.outcome == "correct",
                score=float(payload.get("score") or 0.0),
                # No concept_id: the same observation is already
                # scheduling this concept through the outbox.
            )
        except (TypeError, ValueError):
            # The payload allowlist does not bound the score; a retry would be
            # deduplicated, so a bad turn is skipped, never the batch.
            logger.warning("Unusable chat turn score for user=%s: %r", item.user_id, payload.get("score"))
            continue
        # Best-effort per turn: a failure is rolled back so it cannot take the
        # rest of the batch and the chat streak credit down with it.
        await record_exercise_results_best_effort(db, user, [result])

    await _credit_chat_streak(db, {item.user_id for item in scored})


async def _credit_chat_streak(db: AsyncSession, user_ids: set) -> None:
    """A conversation earns the day's streak once enough of its turns were scored."""
    from app.services.streak_service import (
        CHAT_TURNS_FOR_STREAK,
        chat_turns_today,
        update_user_streak,
    )

    from datetime import date

    from sqlalchemy import select

    from app.core.learner_time import load_learner_clock
    from app.models.progress import Streak
    from app.models.user import User
    from app.services.xp_service import lock_reward_user

    for user_id in user_ids:
        try:
            clock = await load_learner_clock(db, user_id)
            last = await db.scalar(select(Streak.last_activity_date).where(Streak.user_id == user_id))
            if isinstance(last, date) and clock.as_day(last) == clock.today:
                continue
            if await chat_turns_today(db, user_id, clock) >= CHAT_TURNS_FOR_STREAK:
                user = await db.get(User, user_id)
                if user is None:
                    continue
                # The user row before the streak row, like every XP award.
                await lock_reward_user(db, user)
                await update_user_streak(db, user_id, clock)
                await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Failed to credit chat streak for user=%s", user_id)


async def require_learner_state_service(
    x_lexilingo_service_token: str = Header(default=""),
    x_lexilingo_audience: str = Header(default=""),
) -> str:
    if not settings.LEARNER_STATE_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not secrets.compare_digest(
        x_lexilingo_audience, settings.LEARNER_STATE_INTERNAL_AUDIENCE
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid service identity")
    tokens = [settings.LEARNER_STATE_INTERNAL_TOKEN]
    previous_expiry = settings.LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT
    if (
        settings.LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS
        and previous_expiry is not None
        and previous_expiry > datetime.now(UTC)
    ):
        tokens.append(settings.LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS)
    if not x_lexilingo_service_token or not any(
        token and secrets.compare_digest(x_lexilingo_service_token, token) for token in tokens
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid service identity")
    return "ai-service"


@router.post("/batch-get", response_model=LearnerStateBatchGetResponse)
async def batch_get_learner_state(
    request: LearnerStateBatchGetRequest,
    _caller: str = Depends(require_learner_state_service),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LearnerStateBatchGetResponse:
    await _set_learner_statement_timeout(db)
    result = await get_states_for_concepts(db, request.user_id, request.concept_ids)
    return LearnerStateBatchGetResponse(
        state_epoch=result.state_epoch,
        states=[
            LearnerConceptStateResponse.model_validate(row, from_attributes=True).model_copy(
                update={"concept_id": requested}
            )
            for row, requested in zip(result.states, result.requested_ids, strict=True)
        ],
        goal=result.goal,
        interest=result.interest,
        chat_errors=result.chat_errors,
    )


@router.post("/observations:batch", response_model=LearnerObservationBatchResponse)
async def ingest_learner_observation_batch(
    request: LearnerObservationBatchRequest,
    _caller: str = Depends(require_learner_state_service),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LearnerObservationBatchResponse:
    await _set_learner_statement_timeout(db)
    observations = [
        ObservationInput(
            event_id=item.event_id,
            user_id=item.user_id,
            session_id=item.session_id,
            concept_id=item.concept_id,
            outcome=item.outcome,
            confidence=item.confidence,
            observed_at=item.observed_at,
            payload=item.payload,
            source=CHAT_SOURCE,
        )
        for item in request.observations
    ]
    inserted = await ingest_observations(db, observations)
    await db.commit()  # durability boundary: never ACK an uncommitted outbox row
    if inserted:
        wake_learner_state_outbox_worker()
    requested = {item.event_id for item in observations}
    logger.info(
        "learner observations ingested caller=%s accepted=%d duplicates=%d",
        _caller,
        len(inserted),
        len(requested - inserted),
    )
    await _record_turn_skill_evidence(db, observations, inserted)
    return LearnerObservationBatchResponse(
        accepted_event_ids=sorted(inserted),
        duplicate_event_ids=sorted(requested - inserted),
    )
