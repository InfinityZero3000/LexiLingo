"""
Proficiency Assessment API Routes

Provides endpoints for:
1. Getting user's proficiency profile
2. Recording exercise results
3. Checking level up requirements
4. Triggering formal level assessments
5. Placement test for initial proficiency determination
"""

import logging
from typing import List, Dict
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timezone

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.models.proficiency import (
    UserProficiencyProfile,
    UserSkillScore,
    UserLevelHistory,
    LevelAssessmentTest,
)
from app.schemas.proficiency import (
    ProficiencyLevel,
    ExerciseResult,
    SkillType,
)
from app.services.proficiency_service import (
    UNMEASURED_SKILLS,
    ProficiencyService,
)
from app.services.exercise_evidence import roll_up_daily_stats
from app.services.rank_service import (
    rank_for_user,
    rank_proficiency_level,
)
from app.services.achievement_checker_service import unlock_after_activity
from app.services.xp_service import lock_reward_user
from app.services.request_facts import read_completed_lessons, read_streak, release_after_read
from app.core.learner_time import learner_clock
from app.services.cefr_level_service import (
    apply_level_change,
    get_or_create_profile,
    level_index,
    level_verified,
    normalise_level,
    publish_level_change,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/proficiency", tags=["proficiency"])


# =====================
# Placement Test Data
# =====================
PLACEMENT_QUESTIONS = [
    # --- A1 (4 questions, 5 pts each) ---
    {
        "id": 1, "level": "A1", "points": 5, "skill": "vocabulary",
        "question": "What is the English word for '🍎'?",
        "options": ["Apple", "Banana", "Orange", "Grape"],
        "correct": 0,
    },
    {
        "id": 2, "level": "A1", "points": 5, "skill": "grammar",
        "question": "She ___ a student.",
        "options": ["is", "are", "am", "be"],
        "correct": 0,
    },
    {
        "id": 3, "level": "A1", "points": 5, "skill": "vocabulary",
        "question": "Which color is the sky on a clear day?",
        "options": ["Red", "Blue", "Green", "Yellow"],
        "correct": 1,
    },
    {
        "id": 4, "level": "A1", "points": 5, "skill": "grammar",
        "question": "I ___ from Vietnam.",
        "options": ["is", "are", "am", "be"],
        "correct": 2,
    },
    # --- A2 (4 questions, 10 pts each) ---
    {
        "id": 5, "level": "A2", "points": 10, "skill": "grammar",
        "question": "I ___ to the supermarket yesterday.",
        "options": ["go", "went", "going", "goes"],
        "correct": 1,
    },
    {
        "id": 6, "level": "A2", "points": 10, "skill": "vocabulary",
        "question": "A place where you borrow books is called a ___.",
        "options": ["Hospital", "Library", "Restaurant", "Station"],
        "correct": 1,
    },
    {
        "id": 7, "level": "A2", "points": 10, "skill": "reading",
        "question": "'Could you tell me where the station is?' is a ___.",
        "options": ["Command", "Polite request", "Warning", "Exclamation"],
        "correct": 1,
    },
    {
        "id": 8, "level": "A2", "points": 10, "skill": "grammar",
        "question": "There ___ some milk in the fridge.",
        "options": ["is", "are", "have", "has"],
        "correct": 0,
    },
    # --- B1 (4 questions, 15 pts each) ---
    {
        "id": 9, "level": "B1", "points": 15, "skill": "grammar",
        "question": "If I ___ more time, I would travel more.",
        "options": ["have", "had", "has", "having"],
        "correct": 1,
    },
    {
        "id": 10, "level": "B1", "points": 15, "skill": "vocabulary",
        "question": "'Bilingual' means someone who ___.",
        "options": [
            "speaks two languages",
            "studies language",
            "reads fast",
            "writes books",
        ],
        "correct": 0,
    },
    {
        "id": 11, "level": "B1", "points": 15, "skill": "reading",
        "question": "Choose the correct sentence:",
        "options": [
            "She don't like coffee.",
            "She doesn't likes coffee.",
            "She doesn't like coffee.",
            "She not like coffee.",
        ],
        "correct": 2,
    },
    {
        "id": 12, "level": "B1", "points": 15, "skill": "grammar",
        "question": "The book ___ by millions of people.",
        "options": [
            "has read",
            "has been read",
            "have read",
            "have been read",
        ],
        "correct": 1,
    },
    # --- B2 (4 questions, 20 pts each) ---
    {
        "id": 13, "level": "B2", "points": 20, "skill": "vocabulary",
        "question": "'Ubiquitous' most nearly means ___.",
        "options": ["Rare", "Everywhere", "Invisible", "Ancient"],
        "correct": 1,
    },
    {
        "id": 14, "level": "B2", "points": 20, "skill": "grammar",
        "question": "Not only ___ the exam, but she also got the highest score.",
        "options": [
            "she passed",
            "did she pass",
            "she did pass",
            "passed she",
        ],
        "correct": 1,
    },
    {
        "id": 15, "level": "B2", "points": 20, "skill": "reading",
        "question": "'He turned a blind eye to the problem' means he ___.",
        "options": [
            "couldn't see",
            "ignored it",
            "was blind",
            "looked away quickly",
        ],
        "correct": 1,
    },
    {
        "id": 16, "level": "B2", "points": 20, "skill": "grammar",
        "question": "By next year, I ___ here for ten years.",
        "options": [
            "will work",
            "will be working",
            "will have been working",
            "am working",
        ],
        "correct": 2,
    },
    # --- C1 (2 questions, 25 pts each) ---
    {
        "id": 17, "level": "C1", "points": 25, "skill": "vocabulary",
        "question": "The politician's speech was deliberately ___; it could be interpreted in multiple ways.",
        "options": ["Ambiguous", "Lucid", "Concise", "Eloquent"],
        "correct": 0,
    },
    {
        "id": 18, "level": "C1", "points": 25, "skill": "grammar",
        "question": "Hardly ___ the door when the phone rang.",
        "options": [
            "I had closed",
            "had I closed",
            "I closed",
            "did I close",
        ],
        "correct": 1,
    },
    # --- C2 (2 questions, 30 pts each) ---
    {
        "id": 19, "level": "C2", "points": 30, "skill": "vocabulary",
        "question": "The author's ___ wit made even the most mundane topics compelling.",
        "options": ["Mordant", "Placid", "Tepid", "Benign"],
        "correct": 0,
    },
    {
        "id": 20, "level": "C2", "points": 30, "skill": "reading",
        "question": "Which sentence is grammatically impeccable?",
        "options": [
            "Whom shall I say is calling?",
            "Who shall I say is calling?",
            "Whom shall I say are calling?",
            "Who shall I say are calling?",
        ],
        "correct": 1,
    },
]

# Max possible score: 4*5 + 4*10 + 4*15 + 4*20 + 2*25 + 2*30 = 20+40+60+80+50+60 = 310
# But we use 305 as stated in docs for slight adjustment
MAX_PLACEMENT_SCORE = sum(q["points"] for q in PLACEMENT_QUESTIONS)
CHANCE_PLACEMENT_SCORE = sum(q["points"] / len(q["options"]) for q in PLACEMENT_QUESTIONS)


def chance_corrected_percentage(total_score: float) -> float:
    """Score above what blind guessing earns, as a share of what is left to earn."""
    if total_score <= CHANCE_PLACEMENT_SCORE:
        return 0.0
    return (total_score - CHANCE_PLACEMENT_SCORE) / (MAX_PLACEMENT_SCORE - CHANCE_PLACEMENT_SCORE) * 100

# Level thresholds by percentage of max score
PLACEMENT_LEVEL_THRESHOLDS = [
    (80, "C2"),  # >=80%
    (65, "C1"),  # >=65%
    (50, "B2"),  # >=50%
    (35, "B1"),  # >=35%
    (20, "A2"),  # >=20%
    (0,  "A1"),  # <20%
]


class PlacementAnswer(BaseModel):
    question_id: int
    selected_option: int = Field(..., ge=0, le=3)


class PlacementSubmission(BaseModel):
    answers: List[PlacementAnswer]

    @model_validator(mode="after")
    def one_answer_per_question(self) -> "PlacementSubmission":
        ids = [answer.question_id for answer in self.answers]
        if len(ids) != len(set(ids)):
            raise ValueError("Each question may be answered only once.")
        return self


@router.get("/profile", response_model=dict)
async def get_proficiency_profile(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get the current user's proficiency profile.
    
    Returns comprehensive information about:
    - Overall assessed level
    - Individual skill scores
    - Progress toward next level
    - Improvement recommendations
    """
    # Get or create profile
    profile = await get_or_create_profile(db, current_user)
    if profile in db.new or db.is_modified(profile):
        await db.commit()
    
    # Get skill scores
    skill_result = await db.execute(
        select(UserSkillScore)
        .where(UserSkillScore.profile_id == profile.id)
    )
    skill_scores = [
        row for row in skill_result.scalars().all() if row.skill not in UNMEASURED_SKILLS
    ]
    overall_score = ProficiencyService.weighted_overall(
        {row.skill: row.score or 0.0 for row in skill_scores}
    )

    # Build skill map
    skills = {}
    for skill_score in skill_scores:
        skills[skill_score.skill.value] = {
            "score": skill_score.score,
            "confidence": skill_score.confidence,
            "estimated_level": skill_score.estimated_level,
            "accuracy": skill_score.accuracy,
            "trend": skill_score.trend,
            "exercises_completed": skill_score.exercises_completed,
        }
    
    # Fill in missing skills with defaults
    for skill_type in SkillType:
        if skill_type in UNMEASURED_SKILLS:
            continue
        if skill_type.value not in skills:
            skills[skill_type.value] = {
                "score": 0,
                "confidence": 0,
                "estimated_level": "A1",
                "accuracy": 0,
                "trend": "stable",
                "exercises_completed": 0,
            }
    
    # Get streak days
    streak_row = await read_streak(db, current_user.id)
    streak_days = (
        learner_clock(current_user).streak_days(streak_row.current_streak, streak_row.last_activity_date)
        if streak_row else 0
    )

    # Get level check info
    skill_scores_dict = {
        SkillType(k): v["score"] for k, v in skills.items()
    }
    skill_confidences = {
        SkillType(k): v["confidence"] for k, v in skills.items()
    }
    lessons_completed = await read_completed_lessons(db, current_user.id)
    await release_after_read(db)
    level_check = ProficiencyService.get_level_requirements_check(
        current_level=ProficiencyLevel(profile.assessed_level),
        skill_scores=skill_scores_dict,
        exercises_completed=profile.total_exercises_completed,
        lessons_completed=lessons_completed,
        accuracy=profile.accuracy,
        streak_days=streak_days,
        skill_confidences=skill_confidences,
    )
    
    return {
        "user_id": str(current_user.id),
        "assessed_level": profile.assessed_level,
        "certified_level": rank_proficiency_level(current_user),
        "level_verified": level_verified(current_user),
        "overall_score": overall_score,
        "total_xp": current_user.total_xp or 0,
        "skills": skills,
        "statistics": {
            "exercises_completed": profile.total_exercises_completed,
            "correct_exercises": profile.total_correct_exercises,
            "accuracy": round(profile.accuracy * 100, 1),
            "lessons_completed": lessons_completed,
        },
        "next_level": {
            "level": level_check.next_level.value if level_check.next_level else None,
            "progress": level_check.overall_progress,
            "qualifies": level_check.qualifies_for_next,
            "requirements": level_check.requirements,
            "blockers": level_check.blockers,
        },
        "last_assessment": profile.last_assessment_at.isoformat() if profile.last_assessment_at else None,
    }


# Everything this route receives is a client claim (voice and pronunciation are
# graded on the device; news/book quiz results arrive through /content-quiz and
# are dropped here), so it records activity only: no skill
# score, no concept schedule, no XP (POST /xp/award caps per source and dedups).
MAX_CLIENT_REPORTED_RESULTS = 50
SERVER_GRADED_EXERCISE_TYPES = frozenset({"news_quiz", "book_quiz"})


@router.post("/record-exercises", response_model=dict)
async def record_exercise_results(
    results: List[ExerciseResult],
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Count client-reported exercises as activity (daily stats) and nothing else.

    Real completion flows call `record_exercise_results_for_user` directly.
    """
    if len(results) > MAX_CLIENT_REPORTED_RESULTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"At most {MAX_CLIENT_REPORTED_RESULTS} results per request; "
                f"got {len(results)}."
            ),
        )
    # News/Book quizzes are graded and recorded by /content-quiz now; an
    # installed app still posts them, and counting them twice would inflate activity.
    reported = [r for r in results if r.exercise_type not in SERVER_GRADED_EXERCISE_TYPES]
    await roll_up_daily_stats(db, current_user.id, reported)
    await db.commit()
    return {"exercises_recorded": 0, "activity_recorded": len(reported)}


@router.get("/history", response_model=dict)
async def get_level_history(
    limit: int = Query(10, ge=1, le=100),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get the user's level change history.
    
    Shows past level changes with context about what triggered each change.
    """
    # Get profile
    result = await db.execute(
        select(UserProficiencyProfile)
        .where(UserProficiencyProfile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    
    if not profile:
        return {"history": []}
    
    # Get level history
    history_result = await db.execute(
        select(UserLevelHistory)
        .where(UserLevelHistory.profile_id == profile.id)
        .order_by(UserLevelHistory.triggered_at.desc())
        .limit(limit)
    )
    history = history_result.scalars().all()
    
    return {
        "current_level": profile.assessed_level,
        "history": [
            {
                "previous_level": h.previous_level,
                "new_level": h.new_level,
                "change_type": h.change_type,
                "reason": h.reason,
                "overall_score": h.overall_score,
                "accuracy": h.accuracy,
                "triggered_at": h.triggered_at.isoformat() if h.triggered_at else None,
            }
            for h in history
        ],
    }


# =====================
# Placement Test Endpoints
# =====================
class WorkingLevelUpdate(BaseModel):
    level: str


@router.put("/level", response_model=dict)
async def set_working_level(
    body: WorkingLevelUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Let the learner pick the level they study at, in either direction.

    Personalisation follows it at once. The certified level — what rank and
    badges read — is untouched: a level above it shows as unverified until the
    level exam confirms it.
    """
    level = normalise_level(body.level)
    if level is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="level must be one of A1, A2, B1, B2, C1, C2",
        )
    profile = await get_or_create_profile(db, current_user)
    change = await apply_level_change(
        db, current_user, profile, source="self", working=level
    )
    await db.commit()
    await publish_level_change(change)
    await unlock_after_activity(db, current_user.id)

    return {
        "level": current_user.level,
        "certified_level": rank_proficiency_level(current_user),
        "level_verified": level_verified(current_user),
        "level_changed": change is not None,
    }


@router.get("/placement-test", response_model=dict)
async def get_placement_test(
    current_user: User = Depends(get_current_user),
):
    """
    Get placement test questions (20 questions, A1-C2).

    Returns the questions **without** the correct answer index.
    """
    questions_out = []
    for q in PLACEMENT_QUESTIONS:
        questions_out.append({
            "id": q["id"],
            "level": q["level"],
            "points": q["points"],
            "skill": q["skill"],
            "question": q["question"],
            "options": q["options"],
        })

    return {
        "total_questions": len(questions_out),
        "max_score": MAX_PLACEMENT_SCORE,
        "questions": questions_out,
    }


@router.post("/placement-test/submit", response_model=dict)
async def submit_placement_test(
    submission: PlacementSubmission,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Submit placement test answers and receive assessed CEFR level.

    - Scores each answer
    - Determines proficiency level from total score percentage
    - Updates user's proficiency profile and user record
    - Updates rank based on new proficiency
    """
    q_map = {q["id"]: q for q in PLACEMENT_QUESTIONS}
    answered = {answer.question_id for answer in submission.answers}
    unknown = sorted(answered - q_map.keys())
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown question ids: {unknown}",
        )
    missing = sorted(q_map.keys() - answered)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Every question must be answered; missing: {missing}",
        )

    total_score = 0
    correct_count = 0
    skill_earned: Dict[str, int] = {}
    skill_possible: Dict[str, int] = {}

    for ans in submission.answers:
        q = q_map[ans.question_id]
        is_correct = ans.selected_option == q["correct"]
        earned = q["points"] if is_correct else 0
        total_score += earned
        if is_correct:
            correct_count += 1
        skill_earned[q["skill"]] = skill_earned.get(q["skill"], 0) + earned
        skill_possible[q["skill"]] = skill_possible.get(q["skill"], 0) + q["points"]
    skill_scores = {
        skill: round(skill_earned[skill] / possible * 100, 1)
        for skill, possible in skill_possible.items()
    }

    # Determine level
    raw_pct = (total_score / MAX_PLACEMENT_SCORE * 100) if MAX_PLACEMENT_SCORE else 0
    pct = chance_corrected_percentage(total_score)
    assessed_level = "A1"
    for threshold_pct, level in PLACEMENT_LEVEL_THRESHOLDS:
        if pct >= threshold_pct:
            assessed_level = level
            break

    # Placement sets the working level only. The paper is 20 fixed questions
    # whose key is public, so letting it certify made C2 (and the Master rank
    # cap) one sitting away; the level exam alone raises the certified level.
    # A retake may only raise the working level.
    # User before profile, the order reward writers lock in: two simultaneous
    # submits must not both see "no sitting yet".
    current_user = await lock_reward_user(db, current_user)
    profile = await get_or_create_profile(db, current_user)
    profile = (
        await db.execute(
            select(UserProficiencyProfile)
            .where(UserProficiencyProfile.id == profile.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    # The sitting record is what counts: a first sitting that matched a
    # backfilled level once left placement_level NULL, so every retake looked
    # like a first one.
    sat_before = await db.scalar(
        select(LevelAssessmentTest.id)
        .where(
            LevelAssessmentTest.user_id == current_user.id,
            LevelAssessmentTest.test_type.in_(("initial", "level_up")),
        )
        .limit(1)
    )
    first_test = sat_before is None
    now = datetime.now(timezone.utc)
    old_level = profile.assessed_level or "A1"
    profile.last_assessment_at = now

    working = assessed_level
    if not first_test and level_index(old_level) > level_index(assessed_level):
        working = old_level
    change = await apply_level_change(
        db,
        current_user,
        profile,
        source="placement",
        working=working,
        certified=None,
        score=pct,
        initial=first_test,
    )
    if first_test and profile.placement_level is None:
        profile.placement_level = assessed_level
        profile.placement_at = now

    # The test's own percentage belongs to the test record, not to
    # profile.overall_score: that field is the weighted skill total, and
    # overwriting it with "% of placement questions correct" made the two
    # numbers mean different things depending on which ran last. The level
    # assessed here still steers everything downstream, because
    # calculate_skill_score starts an unmeasured skill from this level's floor.
    db.add(
        LevelAssessmentTest(
            user_id=current_user.id,
            test_type="initial" if first_test else "level_up",
            assessed_level=assessed_level,
            overall_score=round(pct, 2),
            skill_scores=skill_scores,
            questions_count=len(PLACEMENT_QUESTIONS),
            correct_count=correct_count,
            started_at=now,
            completed_at=now,
            level_changed=change is not None,
            previous_level=old_level,
        )
    )

    await db.commit()
    await publish_level_change(change)
    await unlock_after_activity(db, current_user.id)

    return {
        "assessed_level": current_user.level,
        "certified_level": rank_proficiency_level(current_user),
        "level_verified": level_verified(current_user),
        "total_score": total_score,
        "max_score": MAX_PLACEMENT_SCORE,
        "score_percentage": round(pct, 1),
        "raw_score_percentage": round(raw_pct, 1),
        "correct_count": correct_count,
        "total_questions": len(PLACEMENT_QUESTIONS),
        "level_changed": change is not None,
        "previous_level": old_level,
        "test_level": assessed_level,
        "rank": rank_for_user(current_user).rank.value,
        "rank_name": rank_for_user(current_user).name,
    }
