"""
Vocabulary API Routes
Phase 3: Spaced Repetition System Endpoints

Endpoints:
- GET    /vocabulary/items          - List available vocabulary
- GET    /vocabulary/items/{id}     - Get vocabulary detail
- GET    /vocabulary/collection     - Get user's vocabulary collection
- POST   /vocabulary/collection     - Add vocabulary to collection
- GET    /vocabulary/due            - Get due vocabulary for review
- POST   /vocabulary/review/{id}    - Submit vocabulary review
- GET    /vocabulary/stats          - Get user vocabulary statistics
"""

import asyncio
import logging
import math
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Awaitable, Callable, List, Optional
import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_time import MAX_ANSWER_MS, elapsed_ms
from app.core.learner_time import learner_clock
from app.core.database import get_db, release_read_transaction
from app.core.dependencies import get_current_user
from app.core.cache import build_cache_key, get_cached, set_cached, delete_cached
from app.clients.ai_service_client import AIServiceClient
from app.models.user import User
from app.models.vocabulary import VocabularyDeckItem, VocabularyItem, VocabularyStatus
from app.crud.vocabulary import (
    USER_SAVED_PLACEHOLDER,
    _public_condition,
    _reviewable_conditions,
    vocabulary_crud,
)
from app.services.streak_service import update_user_streak
from app.services.xp_service import (
    apply_xp_boost,
    invalidate_reward_caches,
    lock_reward_user,
    record_xp_reward,
)
from app.services.vocabulary_translation import schedule_enrichment
from app.schemas.common import MessageResponse
from app.schemas.vocabulary import (
    VocabularyItemResponse,
    UserVocabularyResponse,
    UserVocabularyWithItem,
    UserVocabularyListResponse,
    QuickSaveVocabularyRequest,
    QuickSaveVocabularyResponse,
    AddToDeckResponse,
    AddToCollectionResponse,
    ReviewSubmission,
    ReviewResponse,
    PronunciationEvaluationResponse,
    DueVocabularyResponse,
    VocabularyStatsResponse,
    VocabularyDeckResponse,
    AddToDeckRequest
)

router = APIRouter(tags=["vocabulary"])


def _pronunciation_feedback(score: float) -> tuple[int, str, int]:
    """Map a pronunciation score to UI stars, label, and review quality."""
    if score >= 80:
        return 3, "Amazing", 5
    if score >= 60:
        return 2, "Good", 3
    return 1, "Try again", 1


def _days_until(next_review_date: datetime | None) -> int:
    """Whole days until a scheduled review, rounded up, floor of 1.

    Read off the actual schedule rather than the frozen legacy columns: those
    are no longer written, so `fsrs_scheduled_days or interval` always fell
    through to the column default and reported 1 day for every review.
    """
    if next_review_date is None:
        return 1
    if next_review_date.tzinfo is None:
        next_review_date = next_review_date.replace(tzinfo=timezone.utc)
    seconds = (next_review_date - datetime.now(timezone.utc)).total_seconds()
    return max(1, math.ceil(seconds / 86400))


async def _record_review_proficiency(
    db: AsyncSession,
    current_user: User,
    user_vocab,
    quality: int,
) -> None:
    """Count one finished flashcard review as daily activity.

    The grade is the learner's own, so `vocab_review` moves no skill score.

    Quality is SM-2's 0-5 scale; 3 is the "recalled it, with difficulty"
    boundary the rest of this route already treats as correct.
    """
    from sqlalchemy import select

    from app.models.vocabulary import VocabularyItem
    from app.services.exercise_evidence import record_exercise_results_best_effort
    from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType

    item = await db.scalar(
        select(VocabularyItem).where(VocabularyItem.id == user_vocab.vocabulary_id)
    )
    if item is None:
        return

    level_code = getattr(item.difficulty_level, "value", item.difficulty_level)
    if level_code not in {level.value for level in ProficiencyLevel}:
        level_code = current_user.level if current_user.level in {
            level.value for level in ProficiencyLevel
        } else ProficiencyLevel.A1.value

    await record_exercise_results_best_effort(
        db,
        current_user,
        [
            ExerciseResult(
                exercise_type="vocab_review",
                skill=SkillType.VOCABULARY,
                difficulty_level=ProficiencyLevel(level_code),
                is_correct=quality >= 3,
                score=quality / 5 * 100,
                # Deliberately no concept_id: vocabulary_crud.submit_review
                # already recorded this review against the concept, and
                # record_exercise_results_for_user would schedule it a second
                # time from the same answer.
            )
        ],
        refresh=(user_vocab,),
    )


# ===== Word of the Day =====

async def _catalog_snapshot(db: AsyncSession) -> tuple[int, str]:
    """Keep the size and revision together so a cold daily lookup needs only two queries."""
    key = "vocab_revision:v3"
    cached = await get_cached(key)
    if cached is not None:
        return cached["count"], cached["revision"]

    # The count is of words that may be shown (word of the day picks by it); the stamp
    # sums every updated_at so commits out of timestamp order are visible.
    result = await db.execute(
        select(
            func.count(VocabularyItem.id).filter(
                *_reviewable_conditions(), _public_condition()
            ),
            func.sum(func.extract("epoch", VocabularyItem.updated_at)),
        )
    )
    count, stamp = result.one()
    token = f"{count}-{stamp or 0}"
    await set_cached(key, {"count": count, "revision": token}, ttl=3)
    return count, token


async def _revision(db: AsyncSession) -> str:
    _, revision = await _catalog_snapshot(db)
    return revision


@router.get("/items/revision")
async def vocabulary_revision(db: AsyncSession = Depends(get_db, scope="function")):
    """Opaque version of the public catalogue. No collection data."""
    return JSONResponse({"revision": await _revision(db)}, headers={"Cache-Control": "no-store"})


@router.get("/word-of-day", response_model=VocabularyItemResponse)
async def get_word_of_day(
    db: AsyncSession = Depends(get_db, scope="function"),
) -> VocabularyItemResponse:
    """Return a deterministic word of the day — no auth required.

    Selection: date.toordinal() % reviewable_count, giving a stable word per calendar day.
    Cache each daily selection per catalog revision for up to 24 hours.
    """
    # One word per UTC day for everyone (public, cached); not a learner day.
    today = datetime.now(UTC).date()
    total, revision = await _catalog_snapshot(db)
    cache_key = build_cache_key("word_of_day:v2", revision=revision, date=str(today))
    cached = await get_cached(cache_key)
    if cached:
        return VocabularyItemResponse.model_validate(cached)

    if total == 0:
        raise HTTPException(status_code=404, detail="No vocabulary items found")

    offset = today.toordinal() % total
    item_result = await db.execute(
        select(VocabularyItem)
        .where(*_reviewable_conditions(), _public_condition())
        .order_by(VocabularyItem.created_at, VocabularyItem.id)
        .offset(offset)
        .limit(1)
    )
    item = item_result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Word of the day not available")

    response = VocabularyItemResponse.model_validate(item)
    await set_cached(cache_key, response.model_dump(mode="json"), ttl=86400)
    return response


@router.get("/study", response_model=List[VocabularyItemResponse])
async def get_study_words(
    tag: Optional[str] = Query(None, max_length=50, description="Topic tag"),
    limit: int = Query(20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> List[VocabularyItemResponse]:
    """New words at the learner's level. Nothing is saved until one is graded."""
    from app.services.recommendation_service import discovery_profile
    from app.services.vocabulary_discovery import fresh_vocabulary

    profile = await discovery_profile(db, current_user.id)
    return await fresh_vocabulary(db, current_user.id, profile, limit, tag=tag)


# ===== Vocabulary Items (Master List) =====

@router.get("/word-of-day/me", response_model=VocabularyItemResponse)
async def get_personal_word_of_day(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> VocabularyItemResponse:
    from app.services.recommendation_service import discovery_profile
    from app.services.vocabulary_discovery import personalized_word_of_day

    profile = await discovery_profile(db, current_user.id)
    item = await personalized_word_of_day(db, current_user.id, profile, day=learner_clock(current_user).today)
    if item is None:
        return await get_word_of_day(db)
    # get_db rolls back the assignment and impression if validation fails.
    response = VocabularyItemResponse.model_validate(item)
    await db.commit()
    return response


@router.get("/items", response_model=List[VocabularyItemResponse])
async def get_vocabulary_items(
    course_id: Optional[uuid.UUID] = Query(None, description="Filter by course"),
    lesson_id: Optional[uuid.UUID] = Query(None, description="Filter by lesson"),
    difficulty_level: Optional[str] = Query(None, description="A1, A2, B1, B2, C1, C2"),
    tag: Optional[str] = Query(None, description="Filter by tag (e.g. 'general')"),
    search: Optional[str] = Query(None, min_length=1, max_length=100, description="Search by word"),
    exclude_basic: bool = Query(False, description="Hide function words (ignored when searching)"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get available vocabulary items (master list).
    
    Supports filtering by:
    - course_id: Vocabulary from specific course
    - lesson_id: Vocabulary from specific lesson
    - difficulty_level: CEFR level (A1-C2)
    - tag: Filter by tag
    - search: Partial word match
    """
    if search:
        # Search by word
        items = await vocabulary_crud.search_vocabulary(
            db, search, limit, offset=offset, difficulty_level=difficulty_level
        )
    else:
        # Check cache for non-search queries (TTL 120s)
        cache_key = build_cache_key("vocab_items", revision=await _revision(db), course_id=course_id,
                                    lesson_id=lesson_id,
                                    difficulty_level=difficulty_level,
                                    tag=tag, exclude_basic=exclude_basic,
                                    limit=limit, offset=offset)
        cached = await get_cached(cache_key)
        if cached is not None:
            return JSONResponse(
                content=cached,
                headers={"Cache-Control": "no-cache"},
            )
        
        # List with filters
        items = await vocabulary_crud.get_vocabulary_items(
            db,
            course_id=course_id,
            lesson_id=lesson_id,
            difficulty_level=difficulty_level,
            tag=tag,
            limit=limit,
            offset=offset,
            exclude_basic=exclude_basic,
        )
        
        # Cache the serialized result
        serialized = [
            VocabularyItemResponse.model_validate(item).model_dump(mode="json")
            for item in items
        ]
        await set_cached(cache_key, serialized, ttl=120)
    
    return items


@router.get("/items/count")
async def count_vocabulary_items(
    difficulty_level: Optional[str] = Query(None, description="A1, A2, B1, B2, C1, C2"),
    search: Optional[str] = Query(None, min_length=1, max_length=100),
    exclude_basic: bool = Query(False),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """How many words `/items` can page through under the same filters."""
    cache_key = None
    if not search:
        cache_key = build_cache_key("vocab_items_count", revision=await _revision(db), difficulty_level=difficulty_level,
                                    exclude_basic=exclude_basic)
        cached = await get_cached(cache_key)
        if cached is not None:
            return cached
    total = await vocabulary_crud.count_vocabulary_items(
        db, difficulty_level=difficulty_level, search_term=search, exclude_basic=exclude_basic
    )
    body = {"total": total}
    if cache_key:
        await set_cached(cache_key, body, ttl=300)
    return body


@router.get("/items/{vocabulary_id}", response_model=VocabularyItemResponse)
async def get_vocabulary_item(
    vocabulary_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get vocabulary item details by ID.
    
    Returns:
    - Full vocabulary data with examples, pronunciation, audio
    """
    item = await vocabulary_crud.get_vocabulary_item(db, vocabulary_id)
    
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vocabulary item not found"
        )
    
    return item


# ===== User Vocabulary Collection =====

@router.get("/collection", response_model=UserVocabularyListResponse)
async def get_user_collection(
    vocab_status: Optional[str] = Query(None, alias="status", description="learning, reviewing, mastered"),
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get user's vocabulary collection with pagination.

    Query params:
    - status: Filter by learning status (learning/reviewing/mastered)
    - limit: Results per page (max 1000)
    - offset: Pagination offset

    Returns:
    - User's vocabulary with SRS data + full vocabulary details
    """
    status_filter = None
    if vocab_status:
        try:
            status_filter = VocabularyStatus(vocab_status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid status. Must be one of: learning, reviewing, mastered, archived"
            )
    
    # Auto-seed basic words if missing
    if not current_user.has_seeded_basic_words:
        await vocabulary_crud.ensure_basic_words_for_user(db, current_user)

    # Get user vocabulary with vocabulary items eager-loaded (no N+1)
    user_vocab_list = await vocabulary_crud.get_user_vocabulary_list(
        db,
        user_id=current_user.id,
        status=status_filter,
        limit=limit,
        offset=offset
    )

    decked = set(
        await db.scalars(
            select(VocabularyDeckItem.user_vocabulary_id).where(
                VocabularyDeckItem.user_vocabulary_id.in_([uv.id for uv in user_vocab_list])
            )
        )
    )

    # Build response using the already-loaded relationship
    items_with_vocab = []
    for uv in user_vocab_list:
        vocab_item = uv.vocabulary  # loaded via joinedload — no extra query
        if vocab_item:
            items_with_vocab.append({
                **uv.__dict__,
                "vocabulary": vocab_item,
                "is_due": vocabulary_crud.is_servable_due(uv),
                "accuracy": uv.accuracy,
                "in_deck": uv.id in decked,
            })
    
    total = await vocabulary_crud.count_user_vocabulary(
        db,
        user_id=current_user.id,
        status=status_filter,
    )
    
    return UserVocabularyListResponse(
        items=items_with_vocab,
        total=total,
        limit=limit,
        offset=offset,
        has_more=len(user_vocab_list) == limit
    )


@router.post("/collection", response_model=AddToCollectionResponse, status_code=status.HTTP_201_CREATED)
async def add_to_collection(
    vocabulary_id: uuid.UUID,
    source_type: Optional[str] = Query(None, max_length=30, pattern="^[a-z_]+$"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Add vocabulary to user's personal collection.
    
    Idempotent: Returns existing entry if already added.
    
    Initializes SRS parameters:
    - ease_factor: 2.5 (default)
    - interval: 1 day
    - next_review_date: Tomorrow
    """
    # Verify vocabulary exists
    vocab = await vocabulary_crud.get_vocabulary_item(db, vocabulary_id)
    if not vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vocabulary item not found"
        )
    
    already_in_collection = await vocabulary_crud.get_user_vocabulary(
        db, user_id=current_user.id, vocabulary_id=vocabulary_id
    ) is not None

    # Add to collection (idempotent)
    user_vocab = await vocabulary_crud.add_to_collection(
        db,
        user_id=current_user.id,
        vocabulary_id=vocabulary_id,
        source_type=source_type,
    )
    
    return AddToCollectionResponse.model_validate(user_vocab).model_copy(
        update={"already_in_collection": already_in_collection}
    )


async def _lookup_word(word: str) -> dict:
    """Dictionary + LLM lookup for a word the catalog has no definition for; {} on failure."""
    from app.routes.youtube import _fetch_word_data

    try:
        return await asyncio.wait_for(_fetch_word_data(word), timeout=12.0)
    except Exception as exc:
        logging.getLogger(__name__).warning("Quick-save lookup failed (%s)", type(exc).__name__)
        return {}


@router.post("/collection/quick-save", response_model=QuickSaveVocabularyResponse, status_code=status.HTTP_201_CREATED)
async def quick_save_to_collection(
    request: QuickSaveVocabularyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Quick-save vocabulary from app surfaces (chat/news/youtube/course/etc.).

    Behavior:
    - Normalize selected word
    - Reuse existing master vocabulary item when found
    - Create new master item when missing
    - Add to user collection idempotently
    - A word already collected is made due for review (once per 10 min)
    - An explicit review request puts a newly collected word into today's queue
    """
    normalized_word = vocabulary_crud.normalize_word(request.word)
    if not normalized_word:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid word selection",
        )

    vocab_item = await vocabulary_crud.find_vocabulary_by_word(db, normalized_word)
    created_new_item = False

    needs_lookup = (
        not vocab_item
        and not (request.definition and request.translation)
    ) or (
        vocab_item is not None
        and (vocab_item.definition or "").startswith(USER_SAVED_PLACEHOLDER)
    )
    looked_up = await _lookup_word(normalized_word) if needs_lookup else {}

    if vocab_item is None:
        await vocabulary_crud.lock_word(db, normalized_word)
        vocab_item = await vocabulary_crud.find_vocabulary_by_word(db, normalized_word)

    if vocab_item is None:
        defined_by_lookup = not request.definition and bool(looked_up.get("definition"))
        try:
            vocab_item = await vocabulary_crud.create_vocabulary_item(
                db,
                word=normalized_word,
                definition=request.definition or looked_up.get("definition"),
                translation=request.translation or looked_up.get("translation"),
                part_of_speech=(
                    looked_up.get("part_of_speech") if defined_by_lookup else request.part_of_speech
                ),
                difficulty_level=request.difficulty_level,
                pronunciation=looked_up.get("phonetic"),
            )
            created_new_item = True
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
    else:
        await vocabulary_crud.fill_placeholder_item(
            db,
            vocab_item,
            definition=looked_up.get("definition"),
            translation=looked_up.get("translation"),
            part_of_speech=looked_up.get("part_of_speech"),
            pronunciation=looked_up.get("phonetic"),
        )

    media = looked_up.get("media") or {}
    if (media.get("audio_url") and not vocab_item.audio_url
            and media.get("pos") == vocab_item.part_of_speech.value):
        from app.services.vocabulary_audio import save_media

        await save_media(db, vocab_item.id, vocab_item.word, vocab_item.part_of_speech.value, media)

    existing_user_vocab = await vocabulary_crud.get_user_vocabulary(
        db,
        user_id=current_user.id,
        vocabulary_id=vocab_item.id,
    )
    already_in_collection = existing_user_vocab is not None

    user_vocab = existing_user_vocab or await vocabulary_crud.add_to_collection(
        db,
        user_id=current_user.id,
        vocabulary_id=vocab_item.id,
        review_now=request.review_now,
        source_type=request.source_type[:30] if request.source_type else None,
    )
    rescheduled = (
        await vocabulary_crud.mark_resaved(db, user_vocab)
        if already_in_collection or request.review_now
        else False
    )
    review_scheduled = rescheduled or (
        request.review_now and not already_in_collection and user_vocab.is_due
    )

    note_parts = []
    if request.source_type:
        note_parts.append(f"source:{request.source_type}")
    if request.source_reference:
        note_parts.append(f"ref:{request.source_reference}")
    if request.context_sentence:
        context_snippet = request.context_sentence.strip()
        if len(context_snippet) > 240:
            context_snippet = f"{context_snippet[:237]}..."
        note_parts.append(f"context:{context_snippet}")

    if note_parts:
        metadata_line = " | ".join(note_parts)
        existing_notes = (user_vocab.notes or "").strip()
        if metadata_line not in existing_notes:
            user_vocab.notes = f"{existing_notes}\n{metadata_line}".strip()
            await db.commit()
            await db.refresh(user_vocab)

    review_scheduled = review_scheduled and vocabulary_crud.is_reviewable(vocab_item)

    if request.review_now and review_scheduled:
        await delete_cached(build_cache_key("vocab_stats", user_id=str(current_user.id)))
    await schedule_enrichment(vocab_item)

    return QuickSaveVocabularyResponse(
        user_vocabulary=UserVocabularyResponse.model_validate(user_vocab),
        vocabulary=VocabularyItemResponse.model_validate(vocab_item),
        created_new_item=created_new_item,
        already_in_collection=already_in_collection,
        normalized_word=normalized_word,
        review_scheduled=review_scheduled,
        next_review_date=user_vocab.next_review_date,
        in_review_queue=(
            user_vocab.is_due
            and user_vocab.status != VocabularyStatus.ARCHIVED
            and vocabulary_crud.is_reviewable(vocab_item)
        ),
    )


# ===== Review System =====

@router.post("/pronunciation/evaluate", response_model=PronunciationEvaluationResponse)
async def evaluate_pronunciation(
    request: Request,
    vocabulary_id: uuid.UUID = Form(...),
    audio: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Evaluate a user's pronunciation for a vocabulary item.

    The backend keeps this as a thin authenticated proxy so Flutter only talks
    to backend-service while ai-service owns speech recognition.
    """
    vocab = await vocabulary_crud.get_vocabulary_item(db, vocabulary_id)
    if not vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vocabulary item not found",
        )
    await release_read_transaction(db)

    max_audio_bytes = 20 * 1024 * 1024
    audio_bytes = await audio.read(max_audio_bytes + 1)
    if not audio_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio file is empty",
        )
    if len(audio_bytes) > max_audio_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Audio file exceeds the 20MB limit",
        )

    try:
        ai_data = await AIServiceClient().assess_pronunciation(
            audio_bytes=audio_bytes,
            filename=audio.filename or "recording.wav",
            target_text=vocab.word,
            authorization=request.headers.get("authorization"),
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI service pronunciation assessment failed: {exc.response.status_code}",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI service is unavailable: {exc}",
        ) from exc

    score = float(ai_data.get("overall_score") or ai_data.get("score") or 0.0)
    stars, feedback_label, _quality = _pronunciation_feedback(score)

    return PronunciationEvaluationResponse(
        vocabulary_id=vocabulary_id,
        target_word=vocab.word,
        score=score,
        stars=stars,
        feedback_label=feedback_label,
        transcription=ai_data.get("transcription") or ai_data.get("text"),
        phoneme_scores=ai_data.get("phoneme_scores") or {},
        errors=ai_data.get("errors") or [],
        duration_ms=ai_data.get("duration_ms"),
    )


@router.get("/due", response_model=DueVocabularyResponse)
async def get_due_vocabulary(
    limit: int = Query(20, ge=1, le=50, description="Max words to review"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get vocabulary due for review (SRS-based).
    
    Returns:
    - Up to {limit} words due for review
    - Ordered by next_review_date (oldest first)
    - Includes full vocabulary details
    - Daily progress percentage
    """
    # Auto-seed basic words if missing
    if not current_user.has_seeded_basic_words:
        await vocabulary_crud.ensure_basic_words_for_user(db, current_user)

    # Get due vocabulary
    due_vocab = await vocabulary_crud.get_due_vocabulary(
        db,
        user_id=current_user.id,
        limit=limit
    )
    
    items_with_vocab = []
    for uv in due_vocab:
        vocab_item = uv.vocabulary
        if vocab_item:
            items_with_vocab.append({
                **uv.__dict__,
                "vocabulary": vocab_item,
                "is_due": uv.is_due,
                "accuracy": uv.accuracy
            })
    
    # Calculate progress
    total_due = await vocabulary_crud.count_due_vocabulary(db, current_user.id)
    daily_target = 20

    clock = learner_clock(current_user)
    reviewed_today = await vocabulary_crud.count_reviewed_on(db, current_user.id, *clock.bounds(clock.today))
    progress = min(100.0, reviewed_today / daily_target * 100)
    
    return DueVocabularyResponse(
        items=items_with_vocab,
        total_due=total_due,
        daily_target=daily_target,
        progress_percentage=progress
    )


async def _best_effort_step(
    db: AsyncSession,
    label: str,
    action: Callable[[], Awaitable[None]],
    *,
    isolate: bool = False,
    level: int = logging.ERROR,
) -> None:
    """Run a non-critical side effect without letting it fail the request.

    Set isolate=True when `action` writes to the DB, so a failure rolls back
    only its own savepoint instead of poisoning the caller's transaction
    (and whatever it already recorded before this step ran).
    """
    try:
        if isolate:
            async with db.begin_nested():
                await action()
        else:
            await action()
    except Exception as e:
        logging.getLogger(__name__).log(level, f"{label} error: {e}", exc_info=True)


REVIEW_XP = 10
REVIEW_PAY_GAP = timedelta(hours=20)
NEW_CARDS_PAID_PER_DAY = 30
FIRST_REVIEW_DETAIL = "vocabulary_first_review"


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@router.delete("/collection/{user_vocabulary_id}", response_model=MessageResponse)
async def remove_from_collection(
    user_vocabulary_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delete one saved word with its review schedule. Earned XP is kept."""
    # Same lock as a review, so a review in flight finishes or finds the word gone.
    current_user = await lock_reward_user(db, current_user)
    if not await vocabulary_crud.remove_from_collection(db, current_user.id, user_vocabulary_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved word not found")
    await invalidate_reward_caches(current_user.id)
    return MessageResponse(message="Word removed")


@router.post("/review/{user_vocabulary_id}", response_model=ReviewResponse)
async def submit_review(
    user_vocabulary_id: uuid.UUID,
    review: ReviewSubmission,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Submit a vocabulary review (flashcard answer).
    
    Request body:
    - quality: 0-5 rating (SM-2 algorithm)
      * 5: Perfect (instant recall)
      * 4: Correct after hesitation
      * 3: Correct with difficulty
      * 2: Incorrect but remembered
      * 1: Incorrect, barely remembered
      * 0: Complete blackout
    - time_spent_ms: Time taken to answer
    
    Returns:
    - Updated SRS parameters
    - XP awarded
    - Next review date
    """
    from sqlalchemy import select
    from app.models.vocabulary import UserVocabulary, VocabularyReview
    from app.models.games import XPTransaction
    current_user = await lock_reward_user(db, current_user)
    review_id = review.review_id or uuid.uuid4()

    result = await db.execute(
        select(UserVocabulary).where(UserVocabulary.id == user_vocabulary_id)
    )
    user_vocab = result.scalar_one_or_none()
    
    if not user_vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User vocabulary not found"
        )
    
    if user_vocab.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to review this vocabulary"
        )
    
    existing_review = await db.get(VocabularyReview, review_id)
    if existing_review is not None:
        if existing_review.user_vocabulary_id != user_vocabulary_id:
            raise HTTPException(status_code=409, detail="Review ID already used for another vocabulary")
        existing_xp = await db.scalar(select(XPTransaction).where(
            XPTransaction.user_id == current_user.id,
            XPTransaction.source == "vocab_review",
            XPTransaction.source_id == str(review_id),
        ))
        if existing_xp is None:
            raise HTTPException(status_code=409, detail="Review exists without a reward; reconciliation required")
        return ReviewResponse(
            user_vocabulary=user_vocab, xp_awarded=existing_xp.amount,
            streak_bonus=user_vocab.streak >= 5,
            next_review_in_days=_days_until(user_vocab.next_review_date),
            message="Review already recorded",
        )

    # The learner grades their own card, so the grade is no evidence: a card
    # pays a flat amount, only when the schedule said it was due and a day has
    # passed since its last review (re-saving a word makes it due again), never
    # for a placeholder word, and only so many cards are new each day.
    now = datetime.now(timezone.utc)
    clock = learner_clock(current_user, now)
    day_start = clock.bounds(clock.today)[0]
    last_review_at = await db.scalar(
        select(func.max(VocabularyReview.reviewed_at)).where(
            VocabularyReview.user_vocabulary_id == user_vocabulary_id
        )
    )
    word, definition = (
        await db.execute(
            select(VocabularyItem.word, VocabularyItem.definition).where(VocabularyItem.id == user_vocab.vocabulary_id)
        )
    ).one()
    if last_review_at is None:
        # Deleting a card and saving the word again must not make it a new card.
        last_review_at = await vocabulary_crud.last_deleted_review(
            db, current_user.id, word, now - REVIEW_PAY_GAP
        )
    first_review = last_review_at is None
    if first_review:
        reward_open = await db.scalar(select(func.count(XPTransaction.id)).where(
            XPTransaction.user_id == current_user.id,
            XPTransaction.source == "vocab_review",
            XPTransaction.source_detail == FIRST_REVIEW_DETAIL,
            XPTransaction.amount > 0,
            XPTransaction.created_at >= day_start,
        )) < NEW_CARDS_PAID_PER_DAY
    else:
        reward_open = _aware(now) - _aware(last_review_at) >= REVIEW_PAY_GAP
    due = user_vocab.next_review_date is None or _aware(user_vocab.next_review_date) <= now
    # Study time is the client's (clamped) claim, never more than the server
    # saw pass since this learner's previous review of any card.
    last_user_review_at = await db.scalar(
        select(func.max(UserVocabulary.last_reviewed_at)).where(UserVocabulary.user_id == current_user.id)
    )
    # The ledger remembers a review whose card was deleted.
    last_ledger_at = await db.scalar(
        select(func.max(XPTransaction.created_at)).where(
            XPTransaction.user_id == current_user.id, XPTransaction.source == "vocab_review"
        )
    )
    last_user_review_at = max(
        (_aware(at) for at in (last_user_review_at, last_ledger_at) if at is not None), default=None
    )
    review_ms = review.time_spent_ms or 0
    if last_user_review_at is not None:
        review_ms = min(review_ms, elapsed_ms(last_user_review_at, now, MAX_ANSWER_MS))
    pays = reward_open and due and not (definition or "").startswith(USER_SAVED_PLACEHOLDER)

    # Submit review
    updated_vocab = await vocabulary_crud.submit_review(
        db,
        user_vocabulary_id=user_vocabulary_id,
        quality=review.quality,
        time_spent_ms=review.time_spent_ms,
        commit=False, review_id=review_id,
    )
    
    base_xp = REVIEW_XP if pays else 0
    xp_awarded, xp_boost = await apply_xp_boost(db, current_user.id, base_xp)
    streak_bonus = updated_vocab.streak >= 5

    paid = await record_xp_reward(
        db=db, user=current_user, source="vocab_review",
        source_id=str(review_id), amount=xp_awarded,
        base_amount=base_xp, multiplier=xp_boost,
        source_detail=FIRST_REVIEW_DETAIL if first_review else "vocabulary_review",
        counts_toward_daily_cap=True,
        duration_seconds=review_ms // 1000,
        vocabulary_reviewed=1,
        study_time_minutes=review_ms // 60_000,
    )
    xp_awarded = paid.amount
    updated_vocab.total_xp_earned = (updated_vocab.total_xp_earned or 0) + xp_awarded
    await update_user_streak(db, current_user.id)
    await db.commit()
    await invalidate_reward_caches(current_user.id)

    # Optional enrichment runs after the complete reward/streak transaction.
    # Neither a failed achievement query nor proficiency commit can turn a
    # successful review into a failed request or roll its reward back.
    user_id = current_user.id
    try:
        from app.services import check_achievements_for_user
        async with db.begin_nested():
            await check_achievements_for_user(db, user_id, "vocab_review")
        await db.commit()
        await _record_review_proficiency(db, current_user, updated_vocab, review.quality)
    except Exception:
        logging.getLogger(__name__).warning("Review enrichment failed", exc_info=True)
        await db.rollback()
        await db.refresh(current_user)
        await db.refresh(updated_vocab)
    await invalidate_reward_caches(user_id)

    # Generate message
    messages = {
        5: "Perfect! ",
        4: "Great job! 👍",
        3: "Good effort!",
        2: "Keep practicing!",
        1: "Don't give up!",
        0: "Review the word again"
    }
    
    return ReviewResponse(
        user_vocabulary=updated_vocab,
        xp_awarded=xp_awarded,
        streak_bonus=streak_bonus,
        next_review_in_days=_days_until(updated_vocab.next_review_date),
        message=messages.get(review.quality, "Keep going!")
    )


# ===== Statistics =====

@router.get("/stats", response_model=VocabularyStatsResponse)
async def get_vocabulary_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get user's vocabulary learning statistics.
    
    Returns:
    - Total vocabulary count
    - Breakdown by status (learning/reviewing/mastered)
    - Words due for review
    - Total XP earned
    - Best streak
    """
    cache_key = build_cache_key("vocab_stats", user_id=str(current_user.id))
    cached = await get_cached(cache_key)
    if cached:
        return VocabularyStatsResponse(**cached)
    
    stats = await vocabulary_crud.get_user_vocabulary_stats(db, current_user.id)
    
    result = VocabularyStatsResponse(**stats)
    await set_cached(cache_key, result.model_dump(mode="json"), ttl=30)
    
    return result


# ===== Vocabulary Decks (Custom Collections) =====

@router.post("/decks", response_model=VocabularyDeckResponse, status_code=status.HTTP_201_CREATED)
async def create_deck(
    name: str = Query(..., max_length=100, description="Deck name"),
    description: Optional[str] = Query(None, description="Deck description"),
    color: str = Query("#2196F3", max_length=7, description="Hex color"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Create a new vocabulary deck (custom collection).
    
    Allows users to organize vocabulary into themed groups:
    - Business English
    - Travel Phrases
    - Daily Conversation
    """
    from app.crud.vocabulary import vocabulary_crud
    
    deck = await vocabulary_crud.create_deck(
        db,
        user_id=current_user.id,
        name=name,
        description=description,
        color=color
    )
    
    return deck


@router.get("/decks", response_model=List[VocabularyDeckResponse])
async def get_user_decks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Get all vocabulary decks for current user"""
    decks = await vocabulary_crud.get_user_decks(db, current_user.id)
    return decks


@router.get("/decks/{deck_id}/items", response_model=List[UserVocabularyWithItem])
async def get_deck_items(
    deck_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Get all items inside a specific vocabulary deck"""
    deck = await vocabulary_crud.get_deck(db, deck_id)
    if not deck:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deck not found"
        )
    if deck.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this deck"
        )
    
    items = await vocabulary_crud.get_deck_items(db, deck_id)
    
    # Format to match UserVocabularyWithItem
    result = []
    for uv in items:
        result.append({
            **uv.__dict__,
            "vocabulary": uv.vocabulary,
            "is_due": vocabulary_crud.is_servable_due(uv),
            "accuracy": uv.accuracy
        })
    return result


@router.post("/decks/{deck_id}/items", response_model=AddToDeckResponse)
async def add_to_deck(
    deck_id: uuid.UUID,
    request_data: AddToDeckRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Add a vocabulary item to a custom deck"""
    # Check deck ownership
    deck = await vocabulary_crud.get_deck(db, deck_id)
    if not deck:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deck not found"
        )
    if deck.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to modify this deck"
        )
        
    # Check user vocabulary ownership
    from sqlalchemy import select
    from app.models.vocabulary import UserVocabulary
    
    result = await db.execute(
        select(UserVocabulary).where(UserVocabulary.id == request_data.user_vocabulary_id)
    )
    user_vocab = result.scalar_one_or_none()
    if not user_vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User vocabulary item not found"
        )
    if user_vocab.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to use this vocabulary item"
        )
        
    _, created = await vocabulary_crud.add_to_deck(
        db,
        deck_id=deck_id,
        user_vocabulary_id=request_data.user_vocabulary_id,
        order=request_data.order
    )

    return AddToDeckResponse.model_validate(user_vocab).model_copy(
        update={"already_in_deck": not created}
    )


@router.delete("/decks/{deck_id}", response_model=MessageResponse)
async def delete_deck(
    deck_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Delete a custom vocabulary deck"""
    deck = await vocabulary_crud.get_deck(db, deck_id)
    if not deck:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deck not found"
        )
    if deck.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to delete this deck"
        )
        
    await vocabulary_crud.delete_deck(db, deck_id)
    return MessageResponse(
        message="Deck deleted successfully"
    )


@router.delete("/decks/{deck_id}/items/{user_vocabulary_id}", response_model=MessageResponse)
async def remove_from_deck(
    deck_id: uuid.UUID,
    user_vocabulary_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Remove a vocabulary item from a custom deck"""
    deck = await vocabulary_crud.get_deck(db, deck_id)
    if not deck:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deck not found"
        )
    if deck.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to modify this deck"
        )
        
    removed = await vocabulary_crud.remove_from_deck(db, deck_id, user_vocabulary_id)
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item not found in this deck"
        )
        
    return MessageResponse(
        message="Item removed from deck successfully"
    )
