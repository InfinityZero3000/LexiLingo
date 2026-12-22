"""Best-effort learner-state updates for incorrect game answers."""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.vocabulary import VocabularyCRUD, _public_condition, _vocab_concept_id
from app.models.games import GameWord
from app.models.learner_state import LearnerConceptState
from app.models.vocabulary import (
    UserVocabulary,
    VocabularyItem,
    VocabularyStatus,
)
from app.services.learner_state import (
    grade_to_observation,
    record_concept_observation,
)

logger = logging.getLogger(__name__)
_vocabulary_crud = VocabularyCRUD()

# Retry once on a unique-constraint race: two concurrent wrong answers for the
# same (user, concept) can both see "no row yet" and both attempt to insert.
_MAX_GET_OR_CREATE_ATTEMPTS = 2

# A missed game answer is a lapse, but a softer signal than a failed review:
# games are timed and partly luck, so it must not carry blackout weight.
GAME_LAPSE_QUALITY = 1


async def _apply_lapse(
    db: AsyncSession,
    item: UserVocabulary,
    *,
    user_id: uuid.UUID,
    concept_id: str,
    now: datetime,
) -> LearnerConceptState | None:
    """Record the lapse through the unified learner-state engine.

    This used to run its own SM-2 + FSRS-lite pass and write the legacy
    ease/interval/fsrs_* columns directly, which made game answers and
    vocabulary reviews schedule the same word by two different algorithms —
    whichever ran last won. Scheduling now has a single owner; the legacy
    columns stay frozen as history, exactly as submit_review leaves them.
    """
    outcome, confidence = grade_to_observation(GAME_LAPSE_QUALITY)

    concept_state = await record_concept_observation(
        db,
        user_id=user_id,
        concept_id=concept_id,
        outcome=outcome,
        confidence=confidence,
        source="game_lapse",
        observed_at=now,
    )

    # Keep the row usable as a read-cache for the existing due-list queries.
    if concept_state is not None:
        item.next_review_date = concept_state.next_review_at
    item.last_reviewed_at = now
    item.total_reviews = (item.total_reviews or 0) + 1
    return concept_state


async def _get_or_create_vocabulary_row(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    vocabulary_id: uuid.UUID,
    now: datetime,
) -> UserVocabulary:
    result = await db.execute(
        select(UserVocabulary).where(
            UserVocabulary.user_id == user_id,
            UserVocabulary.vocabulary_id == vocabulary_id,
        )
    )
    user_vocabulary = result.scalar_one_or_none()
    if user_vocabulary is None:
        user_vocabulary = UserVocabulary(
            user_id=user_id,
            vocabulary_id=vocabulary_id,
            source_type="game",
            status=VocabularyStatus.LEARNING,
            ease_factor=2.5,
            interval=1,
            repetitions=0,
            next_review_date=now + timedelta(days=1),
            fsrs_stability=0.0,
            fsrs_difficulty=0.0,
            fsrs_elapsed_days=0,
            fsrs_scheduled_days=0,
            fsrs_reps=0,
            fsrs_lapses=0,
            fsrs_state=0,
            total_reviews=0,
            correct_reviews=0,
            streak=0,
            longest_streak=0,
            total_xp_earned=0,
            added_at=now,
        )
        db.add(user_vocabulary)
        await db.flush()  # surfaces a concurrent-insert IntegrityError here, not later
    return user_vocabulary


async def record_game_vocab_lapse(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    game_word_id: str,
) -> None:
    """Resolve a game word and apply an incorrect vocabulary review."""
    try:
        parsed_game_word_id = uuid.UUID(str(game_word_id))
    except (TypeError, ValueError, AttributeError):
        return

    try:
        result = await db.execute(
            select(GameWord).where(GameWord.id == parsed_game_word_id)
        )
        game_word = result.scalar_one_or_none()
        if game_word is None:
            return

        result = await db.execute(
            select(VocabularyItem)
            .where(
                func.lower(VocabularyItem.word) == game_word.word.lower(),
                # Never enrol a learner in a word somebody else added.
                or_(
                    _public_condition(),
                    exists(
                        select(UserVocabulary.id).where(
                            UserVocabulary.user_id == user_id,
                            UserVocabulary.vocabulary_id == VocabularyItem.id,
                        )
                    ),
                ),
            )
            .order_by(VocabularyItem.id)
            .limit(1)
        )
        vocabulary = result.scalar_one_or_none()
        if vocabulary is None or vocabulary.is_basic:
            return

        for attempt in range(_MAX_GET_OR_CREATE_ATTEMPTS):
            try:
                async with db.begin_nested():
                    now = datetime.now(timezone.utc)
                    user_vocabulary = await _get_or_create_vocabulary_row(
                        db,
                        user_id=user_id,
                        vocabulary_id=vocabulary.id,
                        now=now,
                    )
                    concept_state = await _apply_lapse(
                        db,
                        user_vocabulary,
                        user_id=user_id,
                        concept_id=_vocab_concept_id(vocabulary.word),
                        now=now,
                    )
                    if concept_state is not None:
                        user_vocabulary.status = (
                            _vocabulary_crud.determine_status_from_mastery(
                                concept_state.mastery_probability,
                                concept_state.attempt_count,
                                concept_state.stability_days,
                            )
                        )
                    user_vocabulary.streak = 0
                    await db.flush()
                return
            except IntegrityError:
                if attempt + 1 >= _MAX_GET_OR_CREATE_ATTEMPTS:
                    raise
                continue
    except Exception:
        logger.exception(
            "Failed to record game vocabulary lapse for user %s and word %s",
            user_id,
            game_word_id,
        )
