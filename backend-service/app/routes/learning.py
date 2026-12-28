"""
Learning Session Routes
Endpoints for lesson attempts and learning sessions (Start/Submit/Complete)
"""

import logging
import re
import unicodedata
from typing import List, Optional
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import UTC, datetime, timezone
from uuid import UUID

from app.core.client_time import MAX_ANSWER_MS, elapsed_ms, is_fast_answer, server_attempt_ms
from app.core.content_hash import SERVER_KEYS
from app.core.database import get_db, release_read_transaction
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.refusal import refusal
from app.core.free_form_writing import grade_free_form
from app.clients.ai_service_client import AIServiceClient
from app.services.mistake_notebook_service import lesson_mistake_entry, upsert_mistake
from app.services.audio_rate_limit import enforce_tts_rate_limit
from app.services.concept_ids import FREE_FORM_WRITING_UI_TYPES
from app.services.learner_state import record_concept_observation
from app.services.retention_service import RESUME_ATTEMPT_WITHIN
from app.services.streak_service import record_daily_activity, update_user_streak
from app.core.learner_time import learner_clock
from app.services.xp_service import (
    apply_xp_boost,
    invalidate_reward_caches,
    lock_reward_user,
    record_xp_reward,
)
from app.models.user import User
from app.models.course import Course, Unit, Lesson, UI_TYPE_TO_BASE_TYPE, base_type_for, option_text
from app.models.progress import (
    UserProgress,
    UserCourseProgress,
    LessonAttempt,
    QuestionAttempt,
    Streak
)
from app.schemas.progress import (
    QUESTION_ID_MAX_LENGTH,
    LessonStartResponse,
    AnswerSubmitRequest,
    AnswerSubmitResponse,
    LessonHintRequest,
    LessonHintResponse,
    LessonCompleteResponse,
    ProductiveFeedbackResponse,
    CourseRoadmapResponse,
    UnitProgressRoadmap,
    LessonProgressItem,
)
from app.schemas.course import LessonContentResponse, Exercise, ExerciseOption
from app.services.lesson_hints import build_hint, hint_kind, hints_remaining
from app.services.lesson_productive_grading import (
    build_grading_request,
    feedback_view,
    feedback_visible,
    grade_in_background,
    grading_enabled,
)
from app.services.option_order import learner_option_order
from app.schemas.response import ApiResponse
from app.services import check_achievements_for_user, unit_milestones
from app.services.proficiency_service import ProficiencyService
from app.services.skill_attribution import attribute_exercises
from app.schemas.proficiency import ExerciseResult, GradedBatch, ProficiencyLevel, SkillType
from app.services.exercise_evidence import record_exercise_results_best_effort
from app.crud.course import LessonCRUD
from app.crud.progress import ProgressCRUD

from app.services.lesson_unlock import (
    LOCKED_DETAIL,
    is_lesson_locked,
    completion_ids,
    next_playable_lesson_id,
    playable_lesson_ids,
    playable_lessons,
    sequence_locked_ids,
)

logger = logging.getLogger(__name__)

OUT_OF_HEARTS_DETAIL = "out_of_hearts"

router = APIRouter(prefix="/learning", tags=["Learning Sessions"])


# Keys that state or imply an answer; never sent to a learner before grading.
_ANSWER_KEYS = {
    "correct_answer", "is_correct", "answer", "answers", "accepted_answers",
    "correct", "correct_index", "explanation", "pairs", "expected_items",
}


def _sanitize_lesson_context(value):
    if isinstance(value, dict):
        return {
            key: _sanitize_lesson_context(item)
            for key, item in value.items()
            if key not in _ANSWER_KEYS
        }
    if isinstance(value, list):
        return [_sanitize_lesson_context(item) for item in value]
    return value


# The learner reads or says this sentence, so it is the prompt, not a secret.
_PROMPT_IS_ANSWER_UI_TYPES = {"speaking_repeat", "pronunciation_practice"}
# The learner hears the answer; its audio is made here, so the text stays on the server.
_HEARD_ANSWER_UI_TYPES = {"dictation", "listen_and_choose"}


def _public_exercise(ex: Exercise, lesson_id: UUID) -> Exercise:
    """What a learner may see before answering; the answer comes back from /answer."""
    if (ex.ui_type or "").lower() in _PROMPT_IS_ANSWER_UI_TYPES:
        return ex
    update: dict = {"correct_answer": "", "explanation": None}
    if (ex.ui_type or "") in _HEARD_ANSWER_UI_TYPES and not ex.audio_url:
        update["audio_url"] = f"/learning/lessons/{lesson_id}/exercises/{ex.id}/audio"
    return ex.model_copy(update=update)


def _grading_type(ex: dict, options: list[str]) -> str:
    """Never let a client select a more permissive grading rule."""
    ui_type = ex.get("ui_type")
    grade = base_type_for(ui_type) or ex.get("type")
    if grade in UI_TYPE_TO_BASE_TYPE.values():
        return grade

    # Old lessons without either type are unambiguous only when one displayed
    # choice matches the stored answer under the same rules used for grading.
    if grade in (None, "") and ui_type in (None, "") and len(options) >= 2:
        choices = [_exact_choice(option) for option in options]
        answer = ex.get("correct_answer")
        if isinstance(answer, str) and choices.count(_exact_choice(answer)) == 1:
            return "multiple_choice"
    raise HTTPException(status.HTTP_409_CONFLICT, "Question grading type is missing or unsupported")


def _resolved_exercises(lesson: Lesson) -> dict[str, dict]:
    """Resolve stored questions identically at start, display and submission."""
    raw = lesson.content.get("exercises", []) if isinstance(lesson.content, dict) else []
    if not isinstance(raw, list):
        raise HTTPException(status.HTTP_409_CONFLICT, "Invalid lesson exercises")
    resolved = {}
    for ex in raw:
        key = ex.get("id") if isinstance(ex, dict) else None
        if isinstance(key, bool) or not isinstance(key, (str, int)):
            raise HTTPException(status.HTTP_409_CONFLICT, "Invalid question ID")
        qid = str(key)
        if not qid.strip() or len(qid) > QUESTION_ID_MAX_LENGTH or qid in resolved:
            raise HTTPException(status.HTTP_409_CONFLICT, "Invalid or duplicate question ID")

        options = ex.get("options")
        if options is None:
            options = []
        if not isinstance(options, list):
            raise HTTPException(status.HTTP_409_CONFLICT, "Invalid question options")
        texts = []
        for opt in options:
            text = option_text(opt) if isinstance(opt, (str, dict)) else None
            if not isinstance(text, str) or not text.strip():
                raise HTTPException(status.HTTP_409_CONFLICT, "Invalid option text")
            texts.append(text)
        if ex.get("ui_type") is not None and not isinstance(ex["ui_type"], str):
            raise HTTPException(status.HTTP_409_CONFLICT, "Invalid question UI type")
        resolved[qid] = {**ex, "id": qid, "type": _grading_type(ex, texts), "options": texts}
    return resolved


async def _published_lesson(db: AsyncSession, lesson_id: UUID) -> Lesson:
    """Unpublishing also suspends open attempts and partner access."""
    result = await db.execute(
        select(Lesson)
        .join(Course, Course.id == Lesson.course_id)
        .where(Lesson.id == lesson_id, Course.is_published.is_(True))
    )
    lesson = result.scalar_one_or_none()
    if lesson is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lesson not found")
    return lesson


async def _accessible_lesson(
    db: AsyncSession, lesson_id: UUID, current_user: User | None
) -> Lesson:
    """Check sequence at entry. Partner requests have no learner progress."""
    lesson = await _published_lesson(db, lesson_id)
    if current_user is not None and await is_lesson_locked(db, current_user.id, lesson):
        raise HTTPException(status.HTTP_409_CONFLICT, LOCKED_DETAIL)
    return lesson


@router.get("/lessons/{lesson_id}/exercises/{exercise_id}/audio")
async def get_exercise_audio(
    lesson_id: UUID,
    exercise_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Speech for a listening exercise whose answer is what is spoken."""
    lesson = await _accessible_lesson(db, lesson_id, current_user)
    await enforce_tts_rate_limit(current_user.id)
    ex = _resolved_exercises(lesson).get(exercise_id)
    text = str((ex or {}).get("correct_answer") or "").strip()
    if not ex or str(ex.get("ui_type") or "") not in _HEARD_ANSWER_UI_TYPES or not text:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No audio for this exercise")
    await release_read_transaction(db)
    try:
        audio, media_type = await AIServiceClient().synthesize_speech(
            text=text, authorization=request.headers.get("authorization")
        )
    except httpx.HTTPError as exc:
        logger.warning("Exercise audio synthesis failed: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Audio unavailable") from exc
    return Response(content=audio, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/lessons/{lesson_id}/start", response_model=ApiResponse[LessonStartResponse])
async def start_lesson(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Start a new lesson or resume existing attempt"""
    
    # Match answer/complete lock order. Serialize even when no attempt exists yet.
    current_user = await lock_reward_user(db, current_user)
    lesson = await _accessible_lesson(db, lesson_id, current_user)

    # Validate before closing an exhausted attempt or granting a new one.
    total_questions = len(_resolved_exercises(lesson))
    if total_questions == 0:
        if settings.is_production:
            raise HTTPException(status.HTTP_409_CONFLICT, "Lesson content is missing exercises")
        total_questions = len(_generate_demo_exercises(lesson.title))

    # Check for active attempt (not finished)
    result = await db.execute(
        select(LessonAttempt).where(
            and_(
                LessonAttempt.user_id == current_user.id,
                LessonAttempt.lesson_id == lesson_id,
                LessonAttempt.finished_at.is_(None)
            )
        ).with_for_update().execution_options(populate_existing=True)
    )
    existing = result.scalar_one_or_none()

    now = datetime.now(timezone.utc)
    resumable_until = existing.started_at + RESUME_ATTEMPT_WITHIN if existing else now
    if existing and (existing.lives_remaining <= 0 or resumable_until < now):
        # Its minutes belong to when it was played, not to the day it is closed.
        existing.finished_at = min(now, resumable_until)
        existing.passed = False
        await db.flush()
        existing = None

    if existing:
        answered = (
            await db.execute(
                select(QuestionAttempt.question_id)
                .where(QuestionAttempt.lesson_attempt_id == existing.id)
                .distinct()
            )
        ).scalars().all()
        return ApiResponse(
            success=True,
            message="Resumed lesson",
            data=LessonStartResponse(
                attempt_id=existing.id,
                lesson_id=existing.lesson_id,
                started_at=existing.started_at,
                total_questions=existing.total_questions,
                lives_remaining=existing.lives_remaining,
                hints_available=max(
                    0,
                    hints_remaining(existing.bonus_hints, existing.hints_used),
                ),
                answered_question_ids=[str(q) for q in answered],
            )
        )
    
    # Create new attempt
    new_attempt = LessonAttempt(
        user_id=current_user.id,
        lesson_id=lesson_id,
        started_at=datetime.now(timezone.utc),
        total_questions=total_questions,
        lives_remaining=3,
        hints_used=0,
        bonus_hints=0,
        passed=False,
        score=0,
        xp_earned=0,
        time_spent_ms=0,
        correct_answers=0
    )
    
    db.add(new_attempt)
    await db.commit()
    await db.refresh(new_attempt)
    
    return ApiResponse(
        success=True,
        message="Lesson started",
        data=LessonStartResponse(
            attempt_id=new_attempt.id,
            lesson_id=new_attempt.lesson_id,
            started_at=new_attempt.started_at,
            total_questions=new_attempt.total_questions,
            lives_remaining=3,
            hints_available=3
        )
    )


@router.get("/lessons/{lesson_id}/content", response_model=ApiResponse[LessonContentResponse])
async def get_lesson_content(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Lesson content for a learner: exercises without their answers."""
    return await lesson_content(lesson_id, db, current_user)


async def lesson_content(
    lesson_id: UUID, db: AsyncSession, current_user: Optional[User], *, public: bool = True
) -> ApiResponse[LessonContentResponse]:
    """Lesson content; `public=False` keeps the key for a partner that grades itself."""
    
    lesson = await _accessible_lesson(db, lesson_id, current_user)

    # Parse exercises from lesson.content (JSON field)
    exercises = []
    for ex in _resolved_exercises(lesson).values():
        options = [
            ExerciseOption(id=str(i), text=text)
            for i, text in enumerate(
                learner_option_order(ex["id"], ex.get("ui_type"), ex["options"])
            )
        ] or None
        exercises.append(Exercise(
            id=ex["id"],
            type=ex["type"],
            ui_type=ex.get('ui_type'),
            phase=ex.get('phase'),
            question=ex.get('question', ''),
            options=options,
            correct_answer=str(ex.get('correct_answer', '')),
            explanation=ex.get('explanation'),
            hint=ex.get('hint'),
            hint_kind=hint_kind(ex),
            audio_url=ex.get('audio_url'),
            image_url=ex.get('image_url'),
            difficulty=ex.get('difficulty', 1),
            points=ex.get('points', 10)
        ))

    # If no exercises in DB, generate default exercises for demo
    if not exercises:
        if settings.is_production:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Lesson content is missing exercises",
            )
        exercises = _generate_demo_exercises(lesson.title)
    if public:
        exercises = [_public_exercise(ex, lesson.id) for ex in exercises]

    return ApiResponse(
        success=True,
        message="Lesson content retrieved",
        data=LessonContentResponse(
            id=lesson.id,
            title=lesson.title,
            description=lesson.description,
            outcome=lesson.outcome,
            lesson_type=lesson.lesson_type,
            order_index=lesson.order_index,
            xp_reward=lesson.xp_reward,
            pass_threshold=lesson.pass_threshold,
            estimated_minutes=lesson.estimated_minutes,
            total_exercises=len(exercises),
            exercises=exercises
        )
    )


@router.get("/lessons/{lesson_id}/context")
async def get_lesson_context(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return real lesson context without answer material or demo fallback."""
    lesson = await _accessible_lesson(db, lesson_id, current_user)

    raw_content = lesson.content if isinstance(lesson.content, dict) else {}
    # Evidence about how a lesson was made is for admins, not for the learner's response.
    content = _sanitize_lesson_context({k: v for k, v in raw_content.items() if k not in SERVER_KEYS})
    for ex in content.get("exercises") or []:
        if isinstance(ex, dict) and isinstance(ex.get("options"), list):
            ex["options"] = learner_option_order(
                str(ex.get("id", "")), ex.get("ui_type"), ex["options"]
            )
    return ApiResponse(
        success=True,
        message="Lesson context retrieved",
        data={
            "id": str(lesson.id),
            "title": lesson.title,
            "description": lesson.description,
            "level": content.get("level"),
            "vocabulary": content.get("vocabulary", []),
            "grammar_points": content.get("grammar_points", []),
            "objectives": content.get("objectives", []),
            "content": content,
            "updated_at": lesson.updated_at.isoformat() if lesson.updated_at else None,
        },
    )


def _generate_demo_exercises(lesson_title: str) -> List[Exercise]:
    """Generate placeholder exercises when DB content is empty.
    Uses lesson title as seed to vary which set is shown per lesson.
    """
    title_hash = sum(ord(c) for c in lesson_title) % 5

    exercise_sets = [
        # Set 0: Grammar-focused
        [
            Exercise(
                id="1", type="multiple_choice", ui_type="multiple_choice",
                question="Choose the correct verb form: 'She ___ to work every day.'",
                options=[
                    ExerciseOption(id="0", text="go"),
                    ExerciseOption(id="1", text="goes"),
                    ExerciseOption(id="2", text="going"),
                    ExerciseOption(id="3", text="gone"),
                ],
                correct_answer="goes",
                explanation="Third-person singular (she/he/it) takes verb+s/es in simple present.",
                difficulty=1, points=10
            ),
            Exercise(
                id="2", type="true_false", ui_type="true_or_false",
                question="'They goes to school' is grammatically correct.",
                options=[ExerciseOption(id="0", text="True"), ExerciseOption(id="1", text="False")],
                correct_answer="False",
                explanation="'They' is plural and takes the base verb 'go', not 'goes'.",
                difficulty=1, points=10
            ),
            Exercise(
                id="3", type="fill_blank", ui_type="fill_in_the_blank",
                question="Complete: 'I {blank} studying English right now.'",
                correct_answer="am",
                explanation="Present continuous with 'I' uses 'am + verb-ing'.",
                hint="First-person singular form of 'to be'.",
                difficulty=2, points=15
            ),
            Exercise(
                id="4", type="translate", ui_type="translation_choice",
                question="Choose the correct translation: 'Anh ấy là giáo viên.'",
                options=[
                    ExerciseOption(id="0", text="He is a teacher."),
                    ExerciseOption(id="1", text="She is a teacher."),
                    ExerciseOption(id="2", text="They are teachers."),
                ],
                correct_answer="He is a teacher.",
                explanation="'Anh ấy' means 'He' in Vietnamese.",
                difficulty=1, points=10
            ),
            Exercise(
                id="5", type="fill_blank", ui_type="dialogue_completion",
                question="A: Are you a student? B: Yes, I {blank}.",
                correct_answer="am",
                explanation="Short affirmative answer to 'Are you…?' is 'Yes, I am.'",
                difficulty=1, points=10
            ),
        ],
        # Set 1: Vocabulary-focused
        [
            Exercise(
                id="1", type="multiple_choice", ui_type="vocabulary_flashcard",
                question="Learn the word: 'Persevere'",
                # Never a lone "Got it!": that grades itself correct and pays XP
                # for a tap.
                options=[
                    ExerciseOption(id="0", text="Kiên trì theo đuổi"),
                    ExerciseOption(id="1", text="Bỏ cuộc sớm"),
                    ExerciseOption(id="2", text="Nghỉ ngơi đầy đủ"),
                    ExerciseOption(id="3", text="Thay đổi kế hoạch"),
                ],
                correct_answer="Kiên trì theo đuổi",
                explanation="To persevere means to continue in spite of difficulty.",
                difficulty=1, points=10
            ),
            Exercise(
                id="2", type="matching", ui_type="match_word_to_meaning",
                question="Match the words with their meanings.",
                options=[
                    ExerciseOption(id="0", text="happy"),
                    ExerciseOption(id="1", text="sad"),
                    ExerciseOption(id="2", text="vui vẻ"),
                    ExerciseOption(id="3", text="buồn bã"),
                ],
                correct_answer="happy:vui vẻ, sad:buồn bã",
                explanation="Happy = vui vẻ, Sad = buồn bã in Vietnamese.",
                difficulty=1, points=10
            ),
            Exercise(
                id="3", type="fill_blank", ui_type="fill_in_the_blank",
                question="Complete: 'The {blank} of a word tells you its meaning.'",
                correct_answer="definition",
                explanation="A definition explains what a word means.",
                hint="This is what you find in a dictionary.",
                difficulty=2, points=15
            ),
            Exercise(
                id="4", type="true_false", ui_type="true_or_false",
                question="'Enormous' and 'huge' are synonyms.",
                options=[ExerciseOption(id="0", text="True"), ExerciseOption(id="1", text="False")],
                correct_answer="True",
                explanation="Both 'enormous' and 'huge' mean very large in size.",
                difficulty=1, points=10
            ),
            Exercise(
                id="5", type="multiple_choice", ui_type="collocation_choice",
                question="Complete the phrase: '___ a decision'",
                options=[
                    ExerciseOption(id="0", text="make"),
                    ExerciseOption(id="1", text="do"),
                    ExerciseOption(id="2", text="take"),
                ],
                correct_answer="make",
                explanation="The correct collocation is 'make a decision'.",
                difficulty=2, points=15
            ),
        ],
        # Set 2: Listening / Pronunciation focused
        [
            Exercise(
                id="1", type="multiple_choice", ui_type="multiple_choice",
                question="Which word has a different vowel sound? 'cat / bat / care / hat'",
                options=[
                    ExerciseOption(id="0", text="cat"),
                    ExerciseOption(id="1", text="bat"),
                    ExerciseOption(id="2", text="care"),
                    ExerciseOption(id="3", text="hat"),
                ],
                correct_answer="care",
                explanation="'care' has the /eər/ sound; the others have the short /æ/ vowel sound.",
                difficulty=2, points=15
            ),
            Exercise(
                id="2", type="translate", ui_type="speaking_repeat",
                question="Repeat the sentence: 'Could you please speak more slowly?'",
                correct_answer="Could you please speak more slowly",
                explanation="Practice clear pronunciation of polite requests.",
                difficulty=2, points=15
            ),
            Exercise(
                id="3", type="fill_blank", ui_type="dictation",
                question="Listen and write: '{blank}'",
                correct_answer="Nice to meet you",
                explanation="A common phrase when meeting someone for the first time.",
                difficulty=1, points=10
            ),
            Exercise(
                id="4", type="true_false", ui_type="true_or_false",
                question="In English, the letter 'c' always sounds like /k/.",
                options=[ExerciseOption(id="0", text="True"), ExerciseOption(id="1", text="False")],
                correct_answer="False",
                explanation="'c' can sound like /s/ (as in 'city') or /k/ (as in 'cat').",
                difficulty=2, points=15
            ),
            Exercise(
                id="5", type="translate", ui_type="pronunciation_practice",
                question="Practice pronouncing: 'I would like a cup of coffee, please.'",
                correct_answer="I would like a cup of coffee please",
                explanation="Focus on linking words naturally in natural speech.",
                difficulty=2, points=15
            ),
        ],
        # Set 3: Reading / Writing focused
        [
            Exercise(
                id="1", type="multiple_choice", ui_type="reading_comprehension",
                question="Read and answer: 'Anna wakes up at 7am. She has breakfast and then goes to work.' What does Anna do first after waking up?",
                options=[
                    ExerciseOption(id="0", text="Goes to work"),
                    ExerciseOption(id="1", text="Has breakfast"),
                    ExerciseOption(id="2", text="Takes a shower"),
                ],
                correct_answer="Has breakfast",
                explanation="The text states she has breakfast before going to work.",
                difficulty=1, points=10
            ),
            Exercise(
                id="2", type="fill_blank", ui_type="short_writing_answer",
                question="Write a sentence using the word 'however' to contrast two ideas.",
                correct_answer="However",
                explanation="'However' is used to introduce a contrast or opposing point.",
                hint="Start your sentence with 'However,'",
                difficulty=3, points=20
            ),
            Exercise(
                id="3", type="multiple_choice", ui_type="multiple_choice",
                question="Which linking word shows contrast?",
                options=[
                    ExerciseOption(id="0", text="therefore"),
                    ExerciseOption(id="1", text="furthermore"),
                    ExerciseOption(id="2", text="however"),
                    ExerciseOption(id="3", text="consequently"),
                ],
                correct_answer="however",
                explanation="'However' introduces a contrasting idea, unlike 'therefore' (result) or 'furthermore' (addition).",
                difficulty=2, points=15
            ),
            Exercise(
                id="4", type="fill_blank", ui_type="grammar_correction",
                question="Correct the error: 'He don't like coffee.' → '{blank}'",
                correct_answer="He doesn't like coffee",
                explanation="Third-person singular negative uses 'doesn't' (does not), not 'don't'.",
                difficulty=2, points=15
            ),
            Exercise(
                id="5", type="reorder", ui_type="arrange_the_sentence",
                question="Arrange: 'morning / every / reads / she / the / newspaper'",
                options=[
                    ExerciseOption(id="0", text="she"),
                    ExerciseOption(id="1", text="reads"),
                    ExerciseOption(id="2", text="the"),
                    ExerciseOption(id="3", text="newspaper"),
                    ExerciseOption(id="4", text="every"),
                    ExerciseOption(id="5", text="morning"),
                ],
                correct_answer="she reads the newspaper every morning",
                explanation="Standard word order: Subject + Verb + Object + Time.",
                difficulty=2, points=15
            ),
        ],
        # Set 4: Conversation / Communication focused
        [
            Exercise(
                id="1", type="fill_blank", ui_type="dialogue_completion",
                question="A: What do you do for a living? B: I {blank} as an engineer.",
                correct_answer="work",
                explanation="'Work as + profession' is the standard pattern for talking about your job.",
                difficulty=1, points=10
            ),
            Exercise(
                id="2", type="multiple_choice", ui_type="multiple_choice",
                question="Which response is most polite when someone thanks you?",
                options=[
                    ExerciseOption(id="0", text="Yeah, whatever."),
                    ExerciseOption(id="1", text="You're welcome!"),
                    ExerciseOption(id="2", text="I know."),
                    ExerciseOption(id="3", text="So what?"),
                ],
                correct_answer="You're welcome!",
                explanation="'You're welcome!' is the standard polite response to 'Thank you'.",
                difficulty=1, points=10
            ),
            Exercise(
                id="3", type="matching", ui_type="categorization",
                question="Categorize: formal vs informal greetings",
                options=[
                    ExerciseOption(id="0", text="Good morning"),
                    ExerciseOption(id="1", text="Hey!"),
                    ExerciseOption(id="2", text="Formal"),
                    ExerciseOption(id="3", text="Informal"),
                ],
                correct_answer="Good morning:Formal, Hey!:Informal",
                explanation="'Good morning' is formal; 'Hey!' is informal/casual.",
                difficulty=1, points=10
            ),
            Exercise(
                id="4", type="true_false", ui_type="true_or_false",
                question="'Could you help me?' is more polite than 'Help me!'",
                options=[ExerciseOption(id="0", text="True"), ExerciseOption(id="1", text="False")],
                correct_answer="True",
                explanation="Using 'Could you…?' adds politeness and formality compared to a direct command.",
                difficulty=1, points=10
            ),
            Exercise(
                id="5", type="fill_blank", ui_type="fill_in_the_blank",
                question="Complete: 'I'm {blank} to hear that.' (expressing sympathy)",
                correct_answer="sorry",
                explanation="'I'm sorry to hear that' is a standard expression of sympathy.",
                hint="This word expresses regret or sympathy.",
                difficulty=1, points=10
            ),
        ],
    ]

    return exercise_sets[title_hash]


@router.post("/attempts/{attempt_id}/answer", response_model=ApiResponse[AnswerSubmitResponse])
async def submit_answer(
    attempt_id: UUID,
    request: AnswerSubmitRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ApiResponse[AnswerSubmitResponse]:
    """Submit answer for a question"""
    
    # Use the same lock order as completion: user, then attempt. Answers,
    # hints and completion must serialize before reading the attempt state.
    # Answers only need the learner lock, not a reload of roles and permissions.
    await db.scalar(select(User.id).where(User.id == current_user.id).with_for_update())
    # The previous answer's time rides on the locking select (no extra
    # statement): the user lock above already serialized earlier answers.
    last_answer_at = (
        select(func.max(QuestionAttempt.created_at))
        .where(QuestionAttempt.lesson_attempt_id == LessonAttempt.id)
        .scalar_subquery()
    )
    row = (await db.execute(
        select(LessonAttempt, Lesson, last_answer_at)
        .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
        .join(Course, Course.id == Lesson.course_id)
        .where(
            LessonAttempt.id == attempt_id,
            LessonAttempt.user_id == current_user.id,
            Course.is_published.is_(True),
        )
        .with_for_update(of=LessonAttempt)
        .execution_options(populate_existing=True)
    )).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found")
    attempt, lesson, previous_answer_at = row
    if attempt.finished_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Lesson completed")

    # Read after locking so a concurrent retry sees the first committed answer.
    previous = await db.scalar(
        select(QuestionAttempt)
        .where(
            QuestionAttempt.lesson_attempt_id == attempt_id,
            QuestionAttempt.question_id == str(request.question_id),
        )
        .order_by(QuestionAttempt.is_correct.desc())
        .limit(1)
    )
    if previous is not None:
        _, correct_answer, explanation, _, _ = await _validate_answer(
            lesson=lesson,
            question_id=str(request.question_id),
            user_answer=previous.user_answer,
        )
        return ApiResponse(
            success=True,
            message="Already answered.",
            data=AnswerSubmitResponse(
                question_attempt_id=previous.id,
                is_correct=bool(previous.is_correct),
                correct_answer=correct_answer,
                explanation=explanation,
                xp_earned=0,
                lives_remaining=attempt.lives_remaining,
                hints_remaining=hints_remaining(attempt.bonus_hints, attempt.hints_used),
                current_score=float(attempt.score),
            ),
        )

    if attempt.lives_remaining <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, OUT_OF_HEARTS_DETAIL)

    # Both grading and mastery evidence use the stored exercise type.
    is_correct, correct_answer, explanation, concept_id, graded_as = await _validate_answer(
        lesson=lesson,
        question_id=str(request.question_id),
        user_answer=request.user_answer
    )

    if concept_id:
        await _emit_concept_observation(
            db,
            user_id=current_user.id,
            concept_id=concept_id,
            is_correct=is_correct,
            question_format=graded_as,
        )

    # Calculate XP based on correctness, hint usage, and time. Whether a hint
    # was used is the server's record, not the client's hint_used claim.
    hinted = str(request.question_id) in (attempt.hinted_question_ids or [])
    xp = 10 if is_correct else 0
    if hinted:
        xp = max(0, xp - 3)
    # Server gap since the previous answer (or the start), at most 10 min: the
    # attempt's time. The fast bonus needs the claim and the server to agree.
    answered_at = datetime.now(timezone.utc)
    gap_ms = elapsed_ms(previous_answer_at or attempt.started_at, answered_at, MAX_ANSWER_MS)
    if is_correct and is_fast_answer(request.time_spent_ms, gap_ms):
        xp += 2
    
    # Record question attempt
    import json
    qa = QuestionAttempt(
        lesson_attempt_id=attempt_id,
        question_id=str(request.question_id),
        question_type=graded_as,
        user_answer=json.dumps(request.user_answer) if isinstance(request.user_answer, dict) else str(request.user_answer),
        is_correct=is_correct,
        time_spent_ms=request.time_spent_ms,
        hint_used=hinted,
        confidence_score=request.confidence_score,
        created_at=answered_at,
    )
    db.add(qa)
    
    # Update attempt
    if is_correct:
        attempt.correct_answers += 1
    else:
        attempt.lives_remaining = max(0, attempt.lives_remaining - 1)
    
    # hints_used is counted when the hint is bought (request_hint), not here.
    attempt.score = int((attempt.correct_answers / attempt.total_questions) * 100)
    attempt.xp_earned += xp
    attempt.time_spent_ms = (attempt.time_spent_ms or 0) + gap_ms

    if not is_correct:
        await _note_mistake(db, current_user.id, lesson, str(request.question_id), request.user_answer, answered_at)

    shadow_request = None
    if grading_enabled() and isinstance(request.user_answer, str):
        exercise = _resolved_exercises(lesson).get(str(request.question_id))
        if exercise is not None and _is_free_form_writing(exercise.get("ui_type")):
            course = await db.get(Course, lesson.course_id)
            shadow_request = build_grading_request(
                exercise=exercise,
                question_id=str(request.question_id),
                cefr=str(course.level) if course else "A1",
                answer_text=request.user_answer,
            )

    await db.commit()
    if shadow_request is not None:
        background.add_task(grade_in_background, qa.id, shadow_request, current_user.id)
    
    return ApiResponse(
        success=True,
        message="Correct! Well done!" if is_correct else "Incorrect. Keep trying!",
        data=AnswerSubmitResponse(
            question_attempt_id=qa.id,
            is_correct=is_correct,
            correct_answer=correct_answer,
            explanation=explanation,
            xp_earned=xp,
            lives_remaining=attempt.lives_remaining,
            hints_remaining=hints_remaining(attempt.bonus_hints, attempt.hints_used),
            current_score=float(attempt.score)
        )
    )


async def _note_mistake(
    db: AsyncSession, user_id: UUID, lesson: Lesson, question_id: str, answer: object, now: datetime
) -> None:
    """Put a wrong answer in the mistake notebook, unless we cannot say it was wrong (writing, spoken repeats)."""
    exercise = _resolved_exercises(lesson).get(question_id)
    ui_type = str((exercise or {}).get("ui_type") or "").lower()
    if exercise is None or _is_free_form_writing(ui_type) or ui_type in _PROMPT_IS_ANSWER_UI_TYPES:
        return
    entry = lesson_mistake_entry(
        exercise, lesson_id=lesson.id, lesson_title=lesson.title, submitted_answer=answer
    )
    if entry is None:
        return
    try:
        async with db.begin_nested():
            await upsert_mistake(db, user_id, entry, now)
    except Exception:
        # The notebook is a convenience; it must not lose the graded answer.
        logger.exception("Could not note a lesson mistake")


SPOKEN_GRADE_MAX_BYTES = 5 * 1024 * 1024


@router.post(
    "/attempts/{attempt_id}/questions/{question_id}/spoken-grade",
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_spoken_grade(
    attempt_id: UUID,
    question_id: str,
    background: BackgroundTasks,
    audio: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Shadow-grade the recording behind an already-submitted spoken answer.

    Nothing here changes the answer, XP or any skill score; the grade is only stored.
    """
    if not grading_enabled():
        return {"accepted": False}
    row = (await db.execute(
        select(LessonAttempt, Lesson, QuestionAttempt)
        .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
        .join(QuestionAttempt, QuestionAttempt.lesson_attempt_id == LessonAttempt.id)
        .where(
            LessonAttempt.id == attempt_id,
            LessonAttempt.user_id == current_user.id,
            QuestionAttempt.question_id == question_id,
        )
        .order_by(QuestionAttempt.attempt_number.desc())
        .limit(1)
    )).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    _, lesson, qa = row
    exercise = _resolved_exercises(lesson).get(question_id)
    if exercise is None or (exercise.get("ui_type") or "").lower() not in _PROMPT_IS_ANSWER_UI_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a spoken exercise")
    if qa.productive_grade is not None:
        return {"accepted": False}
    data = await audio.read(SPOKEN_GRADE_MAX_BYTES + 1)
    if not data or len(data) > SPOKEN_GRADE_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Recording is empty or too long")
    course = await db.get(Course, lesson.course_id)
    spoken_exercise = {**exercise, "correct_answer": exercise.get("correct_answer") or exercise.get("question")}
    request = build_grading_request(
        exercise=spoken_exercise,
        question_id=question_id,
        cefr=str(course.level) if course else "A1",
        audio=data,
        skill="speaking",
    )
    background.add_task(grade_in_background, qa.id, request, current_user.id)
    return {"accepted": True}


@router.get("/attempts/{attempt_id}/feedback", response_model=ApiResponse[ProductiveFeedbackResponse])
async def get_productive_feedback(
    attempt_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[ProductiveFeedbackResponse]:
    """Notes on the writing and read-aloud answers of one attempt. Formative: no score, never evidence."""
    if not feedback_visible():
        raise refusal(404, "Feedback is not enabled", {"reason": "feedback_disabled"})
    row = (await db.execute(
        select(LessonAttempt, Lesson)
        .join(Lesson, Lesson.id == LessonAttempt.lesson_id)
        .where(LessonAttempt.id == attempt_id, LessonAttempt.user_id == current_user.id)
    )).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found")
    _, lesson = row
    try:
        exercises = _resolved_exercises(lesson)
    except HTTPException:
        exercises = {}
    answers = (await db.execute(
        select(QuestionAttempt)
        .where(QuestionAttempt.lesson_attempt_id == attempt_id)
        .order_by(QuestionAttempt.created_at, QuestionAttempt.attempt_number)
    )).scalars().all()
    latest = {qa.question_id: qa for qa in answers}
    now = datetime.now(UTC)
    items = []
    for question_id, qa in latest.items():
        ui_type = str((exercises.get(question_id) or {}).get("ui_type") or "").lower()
        if _is_free_form_writing(ui_type):
            kind = "writing"
        elif ui_type in _PROMPT_IS_ANSWER_UI_TYPES:
            kind = "read_aloud"
        else:
            continue
        answered_at = qa.created_at if qa.created_at.tzinfo else qa.created_at.replace(tzinfo=UTC)
        items.append({"question_id": question_id, **feedback_view(qa.productive_grade, answered_at, now, kind)})
    return ApiResponse(success=True, message="Feedback", data=ProductiveFeedbackResponse(items=items))


@router.post("/attempts/{attempt_id}/hint", response_model=ApiResponse[LessonHintResponse])
async def request_hint(
    attempt_id: UUID,
    request: LessonHintRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Spend one hint on a question (3 free per attempt, plus Hint Pack bonus).

    Asking again for the same question returns the same hint for free. The
    answer to it then earns 3 XP less, decided from this record at submit time.
    """
    attempt = (
        await db.execute(
            select(LessonAttempt)
            .where(
                LessonAttempt.id == attempt_id,
                LessonAttempt.user_id == current_user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not attempt:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found")
    if attempt.finished_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Lesson completed")

    lesson = await _published_lesson(db, attempt.lesson_id)

    exercise = _resolved_exercises(lesson).get(request.question_id)
    if exercise is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    hint = build_hint(exercise)
    if hint is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "This question has no hint"
        )

    hinted = list(attempt.hinted_question_ids or [])
    if request.question_id not in hinted:
        if hints_remaining(attempt.bonus_hints, attempt.hints_used) <= 0:
            raise HTTPException(status.HTTP_409_CONFLICT, "no_hints_left")
        attempt.hints_used += 1
        # Reassigned, not appended: a JSON column only saves on assignment.
        attempt.hinted_question_ids = [*hinted, request.question_id]
        await db.commit()

    return ApiResponse(
        success=True,
        message="Hint",
        data=LessonHintResponse(
            kind=hint.kind,
            eliminated=hint.eliminated,
            text=hint.text,
            hints_remaining=hints_remaining(attempt.bonus_hints, attempt.hints_used),
        ),
    )


async def _emit_concept_observation(
    db: AsyncSession,
    *,
    user_id: UUID,
    concept_id: str,
    is_correct: bool,
    question_format: str | None = None,
) -> None:
    """Feed a lesson-exercise answer into the unified learner_concept_state
    engine (same one vocabulary review uses — app/crud/vocabulary.py
    submit_review). Applied synchronously in this request's transaction so
    mastery is immediately queryable, not just eventually via the outbox
    worker. Best-effort: any failure here must never break answer submission."""
    try:
        # SAVEPOINT: a failure here must roll back only this observation,
        # not abort the outer transaction that still needs to persist the
        # QuestionAttempt/lesson-progress writes that follow in the caller.
        async with db.begin_nested():
            await record_concept_observation(
                db,
                user_id=user_id,
                concept_id=concept_id,
                outcome="correct" if is_correct else "incorrect",
                confidence=0.8,
                source="lesson_answer",
                question_format=question_format,
            )
    except Exception:
        logger.exception(
            "Failed to record concept observation for user=%s concept=%s",
            user_id,
            concept_id,
        )


async def _validate_answer(
    lesson: Optional[Lesson],
    question_id: str,
    user_answer: any
) -> tuple[bool, str, str, Optional[str], str]:
    """
    Validate user answer against lesson content.
    Returns (is_correct, correct_answer, explanation, concept_id, grading_type).
    """
    ex = _resolved_exercises(lesson).get(question_id) if lesson else None
    if ex is not None:
        correct_answer = str(ex.get('correct_answer', ''))
        explanation = ex.get('explanation', 'Check the correct answer and try again.')

        ui_type = ex.get("ui_type")
        graded_as = ex["type"]
        is_correct = _answers_match(
            user_answer,
            correct_answer,
            graded_as,
            ui_type,
            str(ex.get("question") or ""),
        )
        # A free-form answer we merely accepted is not evidence about
        # the concept: we know the learner wrote something, not whether
        # they were right. Withholding concept_id keeps that guess out
        # of the BKT/FSRS schedule, which would otherwise move mastery
        # on an outcome nothing actually verified. A spoken repeat is the
        # same: the transcript is client-produced and the sentence is on screen.
        unverified = _is_free_form_writing(ui_type) or (ui_type or "").lower() in _PROMPT_IS_ANSWER_UI_TYPES
        concept_id = None if unverified else ex.get("concept_id")
        return is_correct, correct_answer, explanation, concept_id, graded_as

    # Fallback: look up in the dynamic demo exercise set for this lesson
    if lesson and lesson.exercise_count == 0 and not settings.is_production:
        demo_ex_list = _generate_demo_exercises(lesson.title)
        for demo_ex in demo_ex_list:
            if demo_ex.id == question_id:
                correct_answer = demo_ex.correct_answer
                explanation = demo_ex.explanation or "Check the correct answer and try again."
                is_correct = _answers_match(
                    user_answer,
                    correct_answer,
                    demo_ex.type,
                    demo_ex.ui_type,
                    demo_ex.question,
                )
                return is_correct, correct_answer, explanation, None, demo_ex.type

    raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")


async def _skill_results_for_attempt(
    db: AsyncSession,
    *,
    attempt,
    lesson,
    course,
    lesson_skill: SkillType,
) -> List[ExerciseResult]:
    """One batch per skill the learner actually exercised, counting every question.

    A lesson mixes templates — an IELTS reading lesson carries writing tasks,
    a vocabulary lesson carries dictation — so crediting the whole attempt to
    `lesson.skill` measured the label instead of the work. Each answered
    exercise is attributed from its own `ui_type` (see
    `services/skill_attribution.py`); anything unattributable is left out.

    No exercises or no answered questions means no graded answer, so no evidence
    (the lesson completion itself is already recorded). The lesson's own skill is
    only a fallback when answers exist but no rule attributes them.
    """
    exercises = (
        lesson.content.get("exercises") if isinstance(lesson.content, dict) else None
    )
    if not exercises:
        return []

    rows = await db.execute(
        select(
            QuestionAttempt.question_id,
            QuestionAttempt.is_correct,
            QuestionAttempt.attempt_number,
        ).where(
            QuestionAttempt.lesson_attempt_id == attempt.id
        )
    )
    # Last answer wins: a retried question is stored as a second row.
    outcomes = {
        str(row.question_id): bool(row.is_correct)
        for row in sorted(rows.all(), key=lambda r: r.attempt_number)
    }
    if not outcomes:
        return []

    by_skill = attribute_exercises(exercises, outcomes, lesson_skill=lesson_skill)
    if not by_skill:
        by_skill = {lesson_skill: list(outcomes.values())}

    seconds = attempt.time_spent_ms // 1000
    total_answered = sum(len(v) for v in by_skill.values()) or 1
    return [
        GradedBatch(
            exercise_type="lesson",
            answered_count=len(items),
            correct_count=sum(items),
            skill=skill,
            difficulty_level=ProficiencyLevel(course.level),
            is_correct=all(items),
            score=round(100.0 * sum(items) / len(items), 2),
            # Split the attempt's time across skills by how much of the work
            # each one carried, so a one-exercise skill cannot claim the lot.
            time_spent_seconds=int(seconds * len(items) / total_answered),
            lesson_id=str(attempt.lesson_id),
            course_id=str(lesson.course_id),
        )
        for skill, items in by_skill.items()
    ]


# Types whose answer is typed or assembled text. The client sends "translation"
# (not "translate") and "reorder" builds its sentence from a word bank that has
# no punctuation, so all of them compare on words alone.
_FREE_TEXT_QUESTION_TYPES = {
    "fill_blank", "translate", "translation", "reorder", "listening", "speaking",
}


def _normalize_answer(answer: any, question_type: str) -> str:
    """Normalize answer for comparison"""
    if answer is None:
        return ""

    ans_str = unicodedata.normalize("NFC", str(answer)).strip().lower()

    if question_type in _FREE_TEXT_QUESTION_TYPES:
        import re
        return " ".join(re.sub(r'[^\w\s]', '', ans_str).split())

    # Pair types only: order of pairs is irrelevant. Never inferred from the
    # text, because a choice such as "Why: Magic, fun, friends." contains a ":"
    # and a "," too, and reading it as pairs dropped everything after the first
    # comma, so two different options graded as the same answer.
    if question_type == 'matching':
        try:
            pairs = []
            for part in ans_str.split(','):
                if ':' in part:
                    k, v = part.split(':', 1)
                    pairs.append((k.strip(), v.strip()))
            pairs.sort()
            return ', '.join(f"{k}:{v}" for k, v in pairs)
        except Exception:
            logger.debug("pair normalisation failed; grading the raw answer", exc_info=True)

    # Handle boolean types
    if question_type == 'true_false':
        if ans_str in ['true', 'yes', '1', 'đúng']:
            return 'true'
        elif ans_str in ['false', 'no', '0', 'sai']:
            return 'false'

    return ans_str


_CONTRACTIONS = [
    (re.compile(r"\bwon't\b"), "will not"), (re.compile(r"\bcan't\b|\bcannot\b"), "can not"),
    (re.compile(r"\bshan't\b"), "shall not"), (re.compile(r"(\w)n't\b"), r"\1 not"),
    (re.compile(r"\bi'm\b"), "i am"), (re.compile(r"(\w)'re\b"), r"\1 are"),
    (re.compile(r"(\w)'ve\b"), r"\1 have"), (re.compile(r"(\w)'ll\b"), r"\1 will"),
]


def _expand_contractions(text: str) -> str:
    """Spoken "I'm" and "I am" sound the same, so dictation takes either. 's and 'd stay: they are ambiguous."""
    text = text.replace("\u2019", "'")
    for pattern, full in _CONTRACTIONS:
        text = pattern.sub(full, text)
    return text


# Dictation is graded on what was heard; elsewhere a contraction can be the point of the question.
_HEARD_TYPES = {"dictation", "listen_and_choose"}


def _hyphen_forms(text: str) -> set[str]:
    """A typed answer reads the same with a hyphen as a space or closed up."""
    return {
        " ".join(re.sub(r"[-\u2010-\u2015]", " ", text).split()),
        re.sub(r"[-\u2010-\u2015]", "", text),
    }


# Exercises whose answer is the learner's own words. A model answer exists, but
# it is one acceptable phrasing out of many — "Cartels see soccer as a way to
# gain power." is a correct response to a prompt whose stored answer reads "The
# cartels want to use soccer to gain power", and no string comparison will ever
# agree. Dictation and translation are deliberately absent: those do have one
# right answer, so matching them exactly is correct.
_FREE_FORM_WRITING_UI_TYPES = FREE_FORM_WRITING_UI_TYPES

def _is_free_form_writing(ui_type: Optional[str]) -> bool:
    return str(ui_type or "").lower() in _FREE_FORM_WRITING_UI_TYPES


def _answers_match(
    user_answer: any,
    correct_answer: any,
    question_type: str,
    ui_type: Optional[str] = None,
    question: str = "",
) -> bool:
    if str(ui_type or "").lower() in {
        "speaking_repeat",
        "pronunciation_practice",
    }:
        return _speaking_answers_match(user_answer, correct_answer)

    if _is_free_form_writing(ui_type):
        # Never verbatim: a right answer has many phrasings. What is checkable
        # is that it is English, that a translation carries the model answer's
        # meaning and that a named word was used; see free_form_writing.
        return grade_free_form(str(user_answer or ""), str(correct_answer or ""), question)

    if question_type in _CHOICE_QUESTION_TYPES:
        # The learner picked one of the listed options, so the text is compared
        # as it is: options that differ only in capitals (stress marks, "US"/"us")
        # are different answers.
        return _exact_choice(user_answer) == _exact_choice(correct_answer)

    if question_type in _FREE_TEXT_QUESTION_TYPES:
        raw_user = unicodedata.normalize("NFC", str(user_answer or "")).lower()
        raw_correct = unicodedata.normalize("NFC", str(correct_answer or "")).lower()
        if str(ui_type or "").lower() in _HEARD_TYPES:
            raw_user, raw_correct = _expand_contractions(raw_user), _expand_contractions(raw_correct)
        return bool(
            {_normalize_answer(f, question_type) for f in _hyphen_forms(raw_user)}
            & {_normalize_answer(f, question_type) for f in _hyphen_forms(raw_correct)}
        )

    return _normalize_answer(user_answer, question_type) == _normalize_answer(
        correct_answer,
        question_type,
    )


_CHOICE_QUESTION_TYPES = {"multiple_choice"}


def _exact_choice(value: any) -> str:
    return " ".join(unicodedata.normalize("NFC", str(value or "")).split())


def _speaking_answers_match(
    user_answer: any,
    correct_answer: any,
    approval_threshold: float = 0.85,
) -> bool:
    user_normalized = _normalize_answer(user_answer, "translate")
    correct_normalized = _normalize_answer(correct_answer, "translate")
    if not user_normalized or not correct_normalized:
        return False

    similarity = _text_similarity(user_normalized, correct_normalized)
    return similarity >= approval_threshold


def _text_similarity(first: str, second: str) -> float:
    if first == second:
        return 1.0 if first else 0.0
    if not first or not second:
        return 0.0

    previous = list(range(len(second) + 1))
    for first_index, first_character in enumerate(first):
        current = [first_index + 1]
        for second_index, second_character in enumerate(second):
            substitution_cost = 0 if first_character == second_character else 1
            current.append(
                min(
                    current[second_index] + 1,
                    previous[second_index + 1] + 1,
                    previous[second_index] + substitution_cost,
                )
            )
        previous = current

    longest_length = max(len(first), len(second))
    return (longest_length - previous[-1]) / longest_length


def _stars_for_score(score: float) -> int:
    """Stars awarded for a lesson score."""
    if score >= 90:
        return 3
    if score >= 80:
        return 2
    if score >= 70:
        return 1
    return 0


def _lesson_complete_payload(
    attempt: LessonAttempt, lesson: Lesson, next_lesson_id: UUID | None, achievements: list,
    unit_gems_awarded: int = 0,
    course_progress: float | None = None,
) -> LessonCompleteResponse:
    """Response body for a finished attempt."""
    return LessonCompleteResponse(
        attempt_id=attempt.id,
        passed=attempt.passed,
        final_score=attempt.score,
        pass_threshold=round(lesson.pass_threshold or 80.0),
        total_xp_earned=attempt.xp_earned,
        unit_gems_awarded=unit_gems_awarded,
        course_progress=course_progress,
        time_spent_seconds=attempt.time_spent_ms // 1000,
        accuracy=(
            attempt.correct_answers / attempt.total_questions * 100
            if attempt.total_questions > 0
            else 0
        ),
        stars_earned=_stars_for_score(attempt.score),
        next_lesson_unlocked=next_lesson_id,
        achievements_unlocked=achievements,
        total_questions=attempt.total_questions,
        correct_answers=attempt.correct_answers,
        wrong_answers=attempt.total_questions - attempt.correct_answers,
        hints_used=attempt.hints_used,
    )


@router.post("/attempts/{attempt_id}/complete", response_model=ApiResponse[LessonCompleteResponse])
async def complete_lesson(
    attempt_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Complete lesson attempt, reward and course progress atomically."""
    current_user = await lock_reward_user(db, current_user)
    result = await db.execute(
        select(LessonAttempt).where(
            and_(
                LessonAttempt.id == attempt_id,
                LessonAttempt.user_id == current_user.id
            )
        ).with_for_update().execution_options(populate_existing=True)
    )
    attempt = result.scalar_one_or_none()
    
    if not attempt:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found")

    lesson = await _published_lesson(db, attempt.lesson_id)

    if attempt.finished_at is not None:
        # A retry after a lost response: replay the stored result, award nothing.
        playable_ids = await playable_lesson_ids(db, lesson.course_id)
        next_id = (
            await next_playable_lesson_id(db, lesson, current_user.id, playable_ids)
            if attempt.passed else None
        )
        return ApiResponse(
            success=True,
            message="Congratulations!" if attempt.passed else "Keep practicing!",
            data=_lesson_complete_payload(
                attempt, lesson, next_id, [],
                course_progress=await ProgressCRUD.calculate_course_progress(
                    db, str(current_user.id), str(lesson.course_id), playable_ids
                ),
            ),
        )
    
    # Complete
    attempt.finished_at = datetime.now(timezone.utc)
    attempt.time_spent_ms = server_attempt_ms(attempt.time_spent_ms, attempt.started_at, attempt.finished_at)
    pass_threshold = lesson.pass_threshold or 80.0
    attempt.passed = attempt.score >= pass_threshold
    
    # Update UserProgress
    result = await db.execute(
        select(UserProgress).where(
            and_(
                UserProgress.user_id == current_user.id,
                UserProgress.lesson_id == attempt.lesson_id
            )
        )
    )
    progress = result.scalar_one_or_none()
    
    if not progress:
        progress = UserProgress(
            user_id=current_user.id,
            lesson_id=attempt.lesson_id,
            course_id=lesson.course_id,
            status="completed" if attempt.passed else "in_progress",
            score=attempt.score,
            completed_at=datetime.now(timezone.utc) if attempt.passed else None,
            time_spent_seconds=attempt.time_spent_ms // 1000,
            attempts=1
        )
        db.add(progress)
    else:
        if attempt.passed:
            progress.status = "completed"
            progress.completed_at = datetime.now(timezone.utc)
        progress.score = max(progress.score, attempt.score)
        progress.time_spent_seconds += attempt.time_spent_ms // 1000
        progress.attempts += 1
    
    # Update LessonCompletion (Phase 3 completion table)
    lesson_completion, xp_earned_first_time = await ProgressCRUD.mark_lesson_complete(
        db,
        str(current_user.id),
        str(attempt.lesson_id),
        float(attempt.score),
        pass_threshold,
        commit=False,
        lesson=lesson,
    )
    
    # Decide performance-based XP to award for first-time pass
    xp_to_award = 0
    if attempt.passed and xp_earned_first_time > 0:
        xp_to_award = attempt.xp_earned or lesson.xp_reward or 0
    lesson_base_xp = xp_to_award
    xp_to_award, xp_boost = await apply_xp_boost(db, current_user.id, xp_to_award)
    # Until now this was the running per-answer tally. A failed or repeated
    # lesson pays nothing, so the result screen must not show that tally.
    attempt.xp_earned = xp_to_award

    # Recalculate and update course progress percentage
    playable_ids = await playable_lesson_ids(db, lesson.course_id)
    new_progress = await ProgressCRUD.calculate_course_progress(
        db, str(current_user.id), str(lesson.course_id), playable_ids
    )
    await ProgressCRUD.update_course_progress(
        db,
        str(current_user.id),
        str(lesson.course_id),
        new_progress,
        xp_to_award,
        commit=False,
    )
    
    # Preserve lesson's first-pass, performance-based reward policy. Persist
    # its ledger event in the same transaction as the completed attempt.
    if xp_to_award > 0:
        await record_xp_reward(
            db=db, user=current_user, source="lesson",
            source_id=str(attempt.lesson_id), amount=xp_to_award,
            base_amount=lesson_base_xp, multiplier=xp_boost,
            source_detail="lesson_completion",
            duration_seconds=attempt.time_spent_ms // 1000,
            lessons_completed=1,
            study_time_minutes=attempt.time_spent_ms // 60_000,
        )
    elif attempt.passed:
        # Passed before, so no new XP — but the lesson was still played, and
        # both the completion count and the time at it are real.
        await record_daily_activity(
            db,
            current_user.id,
            lessons_completed=1,
            study_time_minutes=attempt.time_spent_ms // 60_000,
            league=current_user.rank,
            today=learner_clock(current_user).today,
        )


    unit_gems = 0
    if attempt.passed:
        unit_gems = await unit_milestones.reward_passed_unit(db, current_user.id, lesson)
        await update_user_streak(db, current_user.id, learner_clock(current_user))
    
    # Check achievements after a passed lesson; a failed one is practice only.
    unlocked_achievements = []
    try:
        if attempt.passed:
            async with db.begin_nested():
                triggers = ["lesson_complete"] + (["quiz_complete"] if attempt.score == 100 else [])
                unlocked_achievements = await check_achievements_for_user(db, current_user.id, *triggers)
    except Exception as e:
        # Don't fail the lesson completion if achievement check fails
        logger.warning("Achievement check error: %s", e)
    
    await db.commit()

    # CEFR proficiency tracking: one aggregate ExerciseResult per completed
    # lesson. Best-effort — a failure here must not fail the lesson the
    # user just finished. complete_lesson's own "Already completed" guard
    # above (finished_at check) is the idempotency boundary: this only
    # runs once per attempt.
    try:
        course_result = await db.execute(
            select(Course).where(Course.id == lesson.course_id)
        )
        course = course_result.scalar_one_or_none()
        if course and course.level in {lvl.value for lvl in ProficiencyLevel}:
            lesson_skill = ProficiencyService.resolve_lesson_skill(
                lesson.skill, course.skill, course.tags
            )
            results = await _skill_results_for_attempt(
                db,
                attempt=attempt,
                lesson=lesson,
                course=course,
                lesson_skill=lesson_skill,
            )
            await record_exercise_results_best_effort(
                db, current_user, results, refresh=(attempt, lesson)
            )
    except Exception as e:
        logger.warning("Proficiency update error: %s", e)
        # The lookup above can fail too: without this every query below fails
        # and the finished lesson is answered with a 500.
        await db.rollback()
        for instance in (current_user, attempt, lesson):
            await db.refresh(instance)

    await invalidate_reward_caches(current_user.id)

    next_lesson_id = None
    if attempt.passed:
        next_lesson_id = await next_playable_lesson_id(db, lesson, current_user.id, playable_ids)

    return ApiResponse(
        success=True,
        message="Congratulations!" if attempt.passed else "Keep practicing!",
        # check_achievements_for_user returns rich dicts but the schema and the
        # Flutter model expect bare ids; passing the dicts 500'd the reward moment.
        data=_lesson_complete_payload(
            attempt, lesson, next_lesson_id, [a["id"] for a in unlocked_achievements],
            unit_gems_awarded=unit_gems,
            course_progress=new_progress,
        ),
    )


@router.get("/courses/{course_id}/roadmap", response_model=ApiResponse[CourseRoadmapResponse])
async def get_course_roadmap(
    course_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ApiResponse[CourseRoadmapResponse]:
    """Get course roadmap for UI visualization"""
    
    # Get course with units and lessons
    result = await db.execute(
        select(Course, Streak.current_streak, UserCourseProgress.total_xp_earned, Streak.last_activity_date)
        .select_from(Course)
        .outerjoin(Streak, Streak.user_id == current_user.id)
        .outerjoin(
            UserCourseProgress,
            and_(
                UserCourseProgress.user_id == current_user.id,
                UserCourseProgress.course_id == Course.id,
            ),
        )
        .where(Course.id == course_id, Course.is_published.is_(True))
    )
    row = result.one_or_none()
    course = row[0] if row else None
    
    if not course:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Course not found")
    
    # Lessons whose content has no exercises are not playable (start/content
    # both reject them) — hide them so they can't dead-end the unlock chain.
    ordered = await playable_lessons(db, [course.id])
    units_by_id: dict[UUID, Unit] = {}
    lessons_by_unit: dict[UUID, list] = {}
    for lesson in ordered:
        units_by_id[lesson.unit_id] = lesson.Unit
        lessons_by_unit.setdefault(lesson.unit_id, []).append(lesson)

    # Get progress for all lessons
    lesson_ids = [lesson.id for lesson in ordered]
    result = await db.execute(
        select(UserProgress).where(
            and_(
                UserProgress.user_id == current_user.id,
                UserProgress.lesson_id.in_(lesson_ids)
            )
        )
    )
    progress_map = {p.lesson_id: p for p in result.scalars().all()}
    # LessonCompletion is the one record of "passed": course detail, unlock
    # prerequisites and course progress read it, so the roadmap must too.
    passed_ids = await LessonCRUD.get_completed_lesson_ids(
        db, current_user.id, completion_ids(ordered)
    )
    
    current_streak = learner_clock(current_user).streak_days(row[1], row[3])
    total_xp_earned = row[2] if row[2] is not None else 0

    # Build roadmap
    units_roadmap = []
    completed_units = 0
    completed_lessons_count = 0

    sorted_units = list(units_by_id.values())
    locked_ids = sequence_locked_ids(ordered, passed_ids)
    rewards = await unit_milestones.roadmap_rewards(
        db, current_user.id, (unit.id for unit in sorted_units)
    )
    for unit_number, unit in enumerate(sorted_units, start=1):
        lessons_items = []
        unit_completed = 0

        sorted_lessons = lessons_by_unit[unit.id]
        for lesson_index, lesson in enumerate(sorted_lessons):
            progress = progress_map.get(lesson.id)

            is_locked = lesson.id in locked_ids

            is_completed = lesson.id in passed_ids
            if is_completed:
                unit_completed += 1
                completed_lessons_count += 1

            is_current = not is_locked and not is_completed

            lesson_item = LessonProgressItem(
                lesson_id=lesson.id,
                lesson_number=lesson_index + 1,
                title=lesson.title,
                description=lesson.description,
                is_locked=is_locked,
                is_current=is_current,
                is_completed=is_completed,
                best_score=progress.score if progress else None,
                stars_earned=_calc_stars(progress.score) if progress and progress.score else 0,
                attempts_count=progress.attempts if progress else 0,
                completion_percentage=100.0 if is_completed else 0.0,
                icon_url=None,  # Lesson model doesn't have icon_url
                background_color="#4CAF50" if is_completed else "#9E9E9E" if is_locked else "#2196F3"
            )
            lessons_items.append(lesson_item)

        unit_comp = (
            unit_completed / len(sorted_lessons) * 100
            if sorted_lessons
            else 0
        )
        is_unit_current = any(l.is_current for l in lessons_items)

        if unit_comp >= 100:
            completed_units += 1

        unit_roadmap = UnitProgressRoadmap(
            unit_id=unit.id,
            unit_number=unit_number,
            **rewards[unit.id],
            title=unit.title,
            description=unit.description,
            total_lessons=len(sorted_lessons),
            completed_lessons=unit_completed,
            completion_percentage=unit_comp,
            is_current=is_unit_current,
            lessons=lessons_items,
            icon_url=unit.icon_url,
            background_color=unit.background_color or "#2196F3"
        )
        units_roadmap.append(unit_roadmap)
    
    total_lessons = len(lesson_ids)
    overall_comp = (completed_lessons_count / total_lessons * 100) if total_lessons > 0 else 0
    
    return ApiResponse(
        success=True,
        message="Roadmap retrieved",
        data=CourseRoadmapResponse(
            course_id=course.id,
            course_title=course.title,
            level=course.level,
            total_units=len(sorted_units),
            completed_units=completed_units,
            total_lessons=total_lessons,
            completed_lessons=completed_lessons_count,
            completion_percentage=overall_comp,
            total_xp_earned=total_xp_earned,
            current_streak=current_streak,
            units=units_roadmap
        )
    )


def _calc_stars(score: float) -> int:
    """Calculate stars"""
    if score >= 90:
        return 3
    elif score >= 80:
        return 2
    elif score >= 70:
        return 1
    return 0
