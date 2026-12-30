"""
Daily Challenges Routes
Phase 4: Gamification - Daily challenge system for user engagement
"""

import logging
from datetime import date
from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.core.cache import build_cache_key, get_cached, set_cached
from app.core.database import get_db, release_read_transaction
from app.core.single_flight import coalesce_per_user
from app.core.dependencies import get_current_user
from app.core.learner_time import LearnerClock, learner_clock, load_learner_clock
from app.models.user import User
from app.models.progress import LessonCompletion, LessonAttempt, DailyActivity
from app.models.games import GameSession, XPTransaction
from app.models.gamification import ChallengeRewardClaim
from app.models.learner_state import LearnerObservationEvent
from app.models.proficiency import SkillDailyStat, SkillType
from app.models.vocabulary import UserVocabulary
from app.schemas.response import ApiResponse
from app.crud.gamification import WalletCRUD
from app.services.request_facts import read_streak, release_after_read
from app.services.xp_service import (
    capped_duration_seconds, challenge_source_id,
    lock_reward_user, record_xp_reward, invalidate_reward_caches,
)


DAILY_BONUS_XP = 50

router = APIRouter(prefix="/challenges", tags=["Challenges"])


# ============================================================================
# Pydantic Schemas
# ============================================================================

class DailyChallengeResponse(BaseModel):
    id: str
    title: str
    description: str
    icon: str
    category: str  # lesson, vocabulary, streak, xp
    target: int
    current: int
    xp_reward: int
    gems_reward: int = 0  # Optional gems reward
    is_completed: bool
    is_claimed: bool = False  # Whether reward has been claimed
    expires_at: str


class DailyChallengesListResponse(BaseModel):
    date: str
    # The learner's day and when it ends (UTC, ISO): countdowns read these, not the device clock.
    day: str = ""
    day_ends_at: str = ""
    challenges: List[DailyChallengeResponse]
    total_completed: int
    total_challenges: int
    total_claimed: int
    bonus_xp: int  # Bonus for completing all challenges
    bonus_claimed: bool = False


# ============================================================================
# Challenge Definitions
# ============================================================================

DAILY_CHALLENGE_TEMPLATES = [
    {
        "id": "complete_lessons",
        "title": "Lesson Master",
        "description": "Complete {target} lesson(s) today",
        "icon": "📖",
        "category": "lesson",
        "targets": [1, 2, 3],  # Easy, Medium, Hard
        "xp_rewards": [20, 40, 60],
    },
    {
        "id": "review_vocab",
        "title": "Vocabulary Review",
        "description": "Review {target} vocabulary words",
        "icon": "🃏",
        "category": "vocabulary",
        "targets": [5, 10, 20],
        "xp_rewards": [15, 30, 50],
    },
    {
        "id": "earn_xp",
        "title": "XP Hunter",
        "description": "Earn {target} XP today",
        "icon": "⭐",
        "category": "xp",
        "targets": [30, 50, 100],
        "xp_rewards": [10, 25, 45],
    },
    {
        "id": "perfect_lesson",
        "title": "Perfectionist",
        "description": "Get 100% on {target} lesson(s)",
        "icon": "🎯",
        "category": "lesson",
        "targets": [1, 2, 3],
        "xp_rewards": [25, 50, 75],
    },
    {
        "id": "maintain_streak",
        "title": "Keep the Fire",
        "description": "Maintain your learning streak",
        "icon": "🔥",
        "category": "streak",
        "targets": [1, 1, 1],
        "xp_rewards": [15, 15, 15],
    },
    # ==================== NEW TEMPLATES ====================
    {
        "id": "review_flashcards",
        "title": "Flashcard Frenzy",
        "description": "Review {target} flashcards",
        "icon": "🗂️",
        "category": "vocabulary",
        "targets": [10, 20, 30],
        "xp_rewards": [15, 35, 55],
    },
    {
        "id": "quiz_accuracy",
        "title": "Sharp Shooter",
        "description": "Score 80%+ on {target} quiz(zes)",
        "icon": "🏹",
        "category": "lesson",
        "targets": [1, 3, 5],
        "xp_rewards": [15, 35, 60],
    },
    {
        "id": "time_spent",
        "title": "Dedicated Student",
        "description": "Study for {target} minute(s)",
        "icon": "⏱️",
        "category": "time",
        "targets": [10, 20, 30],
        "xp_rewards": [15, 30, 50],
    },
    {
        "id": "new_words",
        "title": "Word Explorer",
        "description": "Learn {target} new word(s)",
        "icon": "📝",
        "category": "vocabulary",
        "targets": [3, 5, 10],
        "xp_rewards": [15, 30, 50],
    },
    {
        "id": "grammar_drill",
        "title": "Grammar Guru",
        "description": "Complete {target} grammar exercise(s)",
        "icon": "📐",
        "category": "lesson",
        "targets": [10, 20, 30],
        "xp_rewards": [20, 40, 60],
    },
    {
        "id": "listening_drill",
        "title": "Active Listener",
        "description": "Complete {target} listening exercise(s)",
        "icon": "🎧",
        "category": "lesson",
        "targets": [5, 10, 15],
        "xp_rewards": [20, 40, 65],
    },
    # ── Content quests ────────────────────────────────────────────────────
    # The library, podcast, video and news surfaces earned XP but counted
    # toward nothing, so a day spent reading looked idle next to one lesson.
    # Progress is read from the XPTransaction rows those surfaces already
    # write — see CONTENT_QUEST_SOURCES.
    {
        "id": "watch_youtube",
        "title": "Screen Time, Well Spent",
        "description": "Watch {target} minute(s) of English video",
        "icon": "📺",
        "category": "content",
        "targets": [5, 15, 30],
        "xp_rewards": [15, 35, 60],
    },
    {
        "id": "listen_podcast",
        "title": "In One Ear",
        "description": "Listen to {target} minute(s) of podcast",
        "icon": "🎙️",
        "category": "content",
        "targets": [5, 15, 30],
        "xp_rewards": [15, 35, 60],
    },
    {
        "id": "read_news",
        "title": "Current Affairs",
        "description": "Pass {target} news quiz(zes)",
        "icon": "📰",
        "category": "content",
        "targets": [1, 2, 3],
        "xp_rewards": [15, 35, 55],
    },
    {
        "id": "read_minutes",
        "title": "Time Well Read",
        "description": "Read for {target} minute(s)",
        "icon": "📖",
        "category": "content",
        "targets": [5, 15, 30],
        "xp_rewards": [15, 35, 60],
    },
    {
        "id": "read_book",
        "title": "Chapter and Verse",
        "description": "Finish {target} book chapter quiz(zes)",
        "icon": "📚",
        "category": "content",
        "targets": [1, 2, 3],
        "xp_rewards": [20, 40, 60],
    },
]


# How each content quest reads its progress out of XPTransaction.
#
# `unit="minutes"` sums `duration_seconds`; `unit="events"` counts rows. Both are
# scoped to today and, where given, to one `source_detail`.
#
# `source_detail` is what keeps these from reading each other's awards: a book
# earns XP for reading time, for reaching a milestone *and* for a chapter quiz,
# so "finish a chapter quiz" must not tick on the other two. `read_minutes`
# spans both reading surfaces because a learner thinks of it as one thing —
# twenty minutes read, whether in an article or a chapter.
CONTENT_QUEST_SOURCES: dict[str, dict] = {
    "watch_youtube": {"sources": ("youtube",), "unit": "minutes"},
    "listen_podcast": {"sources": ("podcast",), "unit": "minutes"},
    "read_minutes": {
        "sources": ("news", "book"),
        "unit": "minutes",
        "source_detail": "reading_time",
    },
    "read_news": {
        "sources": ("news",),
        "unit": "events",
        "source_detail": "news_quiz",
    },
    "read_book": {
        "sources": ("book",),
        "unit": "events",
        "source_detail": "chapter_quiz",
    },
}


def get_challenges_for_user(user_id: UUID, date_seed: date) -> List[dict]:
    """
    Generate daily challenges for a user based on date.
    Uses date as seed for deterministic but varied challenges.
    """
    import random

    # Use date and user_id as seed for consistent daily challenges per user.
    # Its own Random instance, not random.seed(): the module-level seed is
    # process-global, so seeding it here reset the sequence for every other
    # caller of `random` in the same worker.
    seed = int(date_seed.strftime("%Y%m%d")) + sum(user_id.bytes)
    rng = random.Random(seed)

    # Select 4-5 challenges for the day (increased from 3-4), of which exactly
    # one is a content quest.
    #
    # Drawing all of them from one pool would let a day come up three-quarters
    # content, and `claim_daily_bonus` needs *every* challenge done — so a
    # learner who only wanted to do lessons would lose the bonus through no
    # fault of their own. One guaranteed slot also means the library, podcast,
    # video and news surfaces are always worth something, which is the point.
    num_challenges = rng.randint(4, 5)

    content_pool = [t for t in DAILY_CHALLENGE_TEMPLATES if t["category"] == "content"]
    study_pool = [t for t in DAILY_CHALLENGE_TEMPLATES if t["category"] != "content"]

    selected_templates = rng.sample(
        study_pool, min(num_challenges - 1, len(study_pool))
    )
    if content_pool:
        selected_templates.append(rng.choice(content_pool))
    rng.shuffle(selected_templates)

    challenges = []
    for template in selected_templates:
        # Choose difficulty based on random (weighted toward easier)
        difficulty = rng.choices([0, 1, 2], weights=[50, 35, 15])[0]
        
        challenges.append({
            "id": template["id"],
            "title": template["title"],
            "description": template["description"].format(target=template["targets"][difficulty]),
            "icon": template["icon"],
            "category": template["category"],
            "target": template["targets"][difficulty],
            "xp_reward": template["xp_rewards"][difficulty],
        })
    
    return challenges


# Progress numbers per learner, stored as {"day", "progress"}: an entry of another learner
# day is a miss. Writes that go through `invalidate_reward_caches` drop the entry; the TTL
# bounds the writers that do not (vocabulary saves, chat skill evidence, streak updates).
DAILY_CACHE_NAMESPACE = "challenges_daily"
DAILY_CACHE_TTL_SECONDS = 15


# ============================================================================
# Challenge Progress Calculation
# ============================================================================

async def calculate_challenge_progress(
    db: AsyncSession,
    user_id: UUID,
    challenge: dict,
    today: date,
    clock: LearnerClock | None = None,
) -> int:
    """Progress on a challenge within the learner's day `today`."""
    clock = clock or await load_learner_clock(db, user_id)
    today_start, today_end = clock.bounds(today)
    
    if challenge["category"] == "lesson":
        if challenge["id"] == "complete_lessons":
            # Count lessons completed today
            result = await db.execute(
                select(func.count(LessonCompletion.id)).where(
                    and_(
                        LessonCompletion.user_id == user_id,
                        # A failed attempt leaves a row too.
                        LessonCompletion.is_passed.is_(True),
                        LessonCompletion.completed_at >= today_start,
                        LessonCompletion.completed_at < today_end,
                    )
                )
            )
            return result.scalar() or 0
        
        elif challenge["id"] == "perfect_lesson":
            # Count perfect score lessons today
            result = await db.execute(
                select(func.count(LessonCompletion.id)).where(
                    and_(
                        LessonCompletion.user_id == user_id,
                        LessonCompletion.completed_at >= today_start,
                        LessonCompletion.completed_at < today_end,
                        LessonCompletion.best_score == 100,
                    )
                )
            )
            return result.scalar() or 0
        
        elif challenge["id"] == "quiz_accuracy":
            # Count quizzes with score >= 80 today
            result = await db.execute(
                select(func.count(LessonCompletion.id)).where(
                    and_(
                        LessonCompletion.user_id == user_id,
                        LessonCompletion.completed_at >= today_start,
                        LessonCompletion.completed_at < today_end,
                        LessonCompletion.best_score >= 80,
                    )
                )
            )
            return result.scalar() or 0
        
        elif challenge["id"] in ("grammar_drill", "listening_drill"):
            # Count what the exercises actually measured, not how many lessons
            # were finished — counting completions let a vocabulary lesson tick
            # "Grammar Guru". SkillDailyStat is the per-(user, day, skill)
            # rollup the proficiency engine already writes.
            skill = (
                SkillType.GRAMMAR
                if challenge["id"] == "grammar_drill"
                else SkillType.LISTENING
            )
            result = await db.execute(
                select(SkillDailyStat.attempts).where(
                    and_(
                        SkillDailyStat.user_id == user_id,
                        SkillDailyStat.day == today,
                        SkillDailyStat.skill == skill,
                    )
                )
            )
            attempts = result.scalar() or 0
            if skill == SkillType.GRAMMAR:
                # Free play no longer writes proficiency stats. Older sessions
                # lack this counter and are already included in the daily rollup.
                game_result = await db.execute(
                    select(func.sum(GameSession.session_data["challenge_answers"].as_integer()))
                    .where(
                        GameSession.user_id == user_id,
                        GameSession.game_type.in_(("grammar_quiz", "fill_blank")),
                        GameSession.completed_at >= today_start,
                        GameSession.completed_at < today_end,
                    )
                )
                attempts += game_result.scalar() or 0
            return attempts
    
    elif challenge["category"] == "vocabulary":
        if challenge["id"] == "new_words":
            # Count newly added vocabulary today
            result = await db.execute(
                select(func.count(UserVocabulary.id)).where(
                    and_(
                        UserVocabulary.user_id == user_id,
                        UserVocabulary.added_at >= today_start,
                        UserVocabulary.added_at < today_end,
                    )
                )
            )
            return result.scalar() or 0
        
        # review_vocab and review_flashcards: different words, read from the review's observation,
        # which outlives a deleted card.
        result = await db.execute(
            select(func.count(func.distinct(LearnerObservationEvent.concept_id))).where(
                LearnerObservationEvent.user_id == user_id,
                LearnerObservationEvent.source == "vocab_review",
                LearnerObservationEvent.created_at >= today_start,
                LearnerObservationEvent.created_at < today_end,
            )
        )
        return result.scalar() or 0
    
    elif challenge["category"] == "xp":
        # Query actual XP earned today from DailyActivity
        result = await db.execute(
            select(DailyActivity.xp_earned).where(
                and_(
                    DailyActivity.user_id == user_id,
                    DailyActivity.activity_date == today,
                )
            )
        )
        daily_xp = result.scalar()
        if daily_xp is not None:
            return daily_xp
        
        # Fallback: sum XP from lesson attempts today
        result = await db.execute(
            select(func.coalesce(func.sum(LessonAttempt.xp_earned), 0)).where(
                and_(
                    LessonAttempt.user_id == user_id,
                    LessonAttempt.finished_at >= today_start,
                    LessonAttempt.finished_at < today_end,
                )
            )
        )
        return result.scalar() or 0
    
    elif challenge["category"] == "time":
        # Real minutes at the exercise: the server-timed answer gaps the lesson
        # flow accumulates, never the client's claim. This used to sit under
        # the "xp" category, so "Study for 10 minutes" was met by 10 XP.
        result = await db.execute(
            select(func.coalesce(func.sum(LessonAttempt.time_spent_ms), 0)).where(
                and_(
                    LessonAttempt.user_id == user_id,
                    LessonAttempt.finished_at >= today_start,
                    LessonAttempt.finished_at < today_end,
                )
            )
        )
        return int(result.scalar() or 0) // 60_000

    elif challenge["category"] == "content":
        spec = CONTENT_QUEST_SOURCES.get(challenge["id"])
        if spec is None:
            return 0

        conditions = [
            XPTransaction.user_id == user_id,
            XPTransaction.source.in_(spec["sources"]),
            XPTransaction.created_at >= today_start,
            XPTransaction.created_at < today_end,
        ]
        if spec.get("source_detail"):
            conditions.append(XPTransaction.source_detail == spec["source_detail"])

        if spec["unit"] == "events":
            result = await db.execute(
                select(func.count(XPTransaction.id)).where(and_(*conditions))
            )
            return int(result.scalar() or 0)

        # Minutes. `duration_seconds` is what the client claimed, so cap each
        # award the same way study time does — one forged number must not
        # complete a 30-minute quest on its own.
        result = await db.execute(
            select(func.coalesce(func.sum(capped_duration_seconds()), 0)).where(
                and_(*conditions, XPTransaction.duration_seconds.isnot(None))
            )
        )
        return int(result.scalar() or 0) // 60

    elif challenge["category"] == "streak":
        # Check if user has been active today
        streak = await read_streak(db, user_id)
        if streak and clock.as_day(streak.last_activity_date) == today:
            return 1
        return 0
    
    return 0


def _claimed_on(clock: LearnerClock, day: date):
    """A claim belongs to `day` if it was made in it, or was stamped with its first instant."""
    start, end = clock.bounds(day)
    return or_(
        ChallengeRewardClaim.claim_date == start,
        and_(ChallengeRewardClaim.claimed_at >= start, ChallengeRewardClaim.claimed_at < end),
    )


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/daily", response_model=ApiResponse[DailyChallengesListResponse])
@coalesce_per_user("challenges_daily")
async def get_daily_challenges(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get today's daily challenges for the current user.
    
    Challenges are generated based on date and user ID for consistency.
    Each challenge has:
    - Target goal to achieve
    - Current progress
    - XP reward upon completion
    - Expiration time (end of day)
    """
    clock = learner_clock(current_user)
    today = clock.today
    day_ends_at = clock.bounds(today)[1].isoformat()
    cache_key = build_cache_key(DAILY_CACHE_NAMESPACE, user_id=str(current_user.id))
    challenges = get_challenges_for_user(current_user.id, today)

    # Before the first query: a warm read holds no transaction across Redis.
    cached = await get_cached(cache_key)

    claims_result = await db.execute(
        select(ChallengeRewardClaim.challenge_id).where(
            ChallengeRewardClaim.user_id == current_user.id,
            _claimed_on(clock, today),
        )
    )
    claimed_ids = set(c for c in claims_result.scalars().all())
    
    # Calculate progress for each challenge
    challenge_responses = []
    total_completed = 0
    total_claimed = 0
    
    # Claim state is always read fresh above. Only the progress numbers are cached: within a
    # day they only grow, and the claim endpoints recompute them from the database, so a
    # stale number can delay a "done" tick but never lets a reward through.
    progress = cached.get("progress") if isinstance(cached, dict) and cached.get("day") == today.isoformat() else None
    if not isinstance(progress, dict) or any(c["id"] not in progress for c in challenges):
        progress = {}
        for challenge in challenges:
            progress[challenge["id"]] = await calculate_challenge_progress(
                db, current_user.id, challenge, today, clock
            )
        await release_read_transaction(db)
        await set_cached(
            cache_key, {"day": today.isoformat(), "progress": progress}, ttl=DAILY_CACHE_TTL_SECONDS
        )

    for challenge in challenges:
        current = progress[challenge["id"]]
        is_completed = current >= challenge["target"]
        is_claimed = challenge["id"] in claimed_ids
        
        if is_completed:
            total_completed += 1
        if is_claimed:
            total_claimed += 1
        
        challenge_responses.append(DailyChallengeResponse(
            id=challenge["id"],
            title=challenge["title"],
            description=challenge["description"],
            icon=challenge["icon"],
            category=challenge["category"],
            target=challenge["target"],
            current=min(current, challenge["target"]),  # Cap at target
            xp_reward=challenge["xp_reward"],
            gems_reward=challenge.get("gems_reward", 0),
            is_completed=is_completed,
            is_claimed=is_claimed,
            expires_at=day_ends_at,
        ))
    
    await release_after_read(db)

    # Bonus XP for completing all challenges
    bonus_xp = DAILY_BONUS_XP
    bonus_claimed = "daily_bonus" in claimed_ids

    return ApiResponse(
        success=True,
        message="Daily challenges retrieved",
        data=DailyChallengesListResponse(
            date=today.isoformat(),
            day=today.isoformat(),
            day_ends_at=day_ends_at,
            challenges=challenge_responses,
            total_completed=total_completed,
            total_challenges=len(challenges),
            total_claimed=total_claimed,
            bonus_xp=bonus_xp,
            bonus_claimed=bonus_claimed,
        )
    )


@router.post("/daily/bonus/claim", response_model=ApiResponse[dict])
async def claim_daily_bonus(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Claim bonus reward for completing all daily challenges.

    Requirements:
    - All challenges must be completed
    - Bonus can only be claimed once per day
    """
    from app.services.item_effects_service import ItemEffectsService

    current_user = await lock_reward_user(db, current_user)
    clock = learner_clock(current_user)
    today = clock.today
    today_start = clock.bounds(today)[0]
    challenges = get_challenges_for_user(current_user.id, today)

    # Check if bonus already claimed
    existing_claim = await db.execute(
        select(ChallengeRewardClaim.id).where(
            ChallengeRewardClaim.user_id == current_user.id,
            ChallengeRewardClaim.challenge_id == "daily_bonus",
            _claimed_on(clock, today),
        ).limit(1)
    )
    if existing_claim.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bonus already claimed today"
        )

    # Check all challenges completed
    total_completed = 0
    for challenge in challenges:
        current = await calculate_challenge_progress(db, current_user.id, challenge, today, clock)
        if current >= challenge["target"]:
            total_completed += 1

    if total_completed < len(challenges):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Complete all challenges first. Progress: {total_completed}/{len(challenges)}"
        )

    bonus_xp = DAILY_BONUS_XP
    bonus_gems = 10

    # Apply XP boost
    effects_service = ItemEffectsService(db)
    multiplier = await effects_service.get_xp_multiplier(current_user.id)
    boosted_xp = int(bonus_xp * multiplier)

    # Create claim record first — the unique constraint on
    # (user_id, challenge_id, claim_date) is the real race guard; the
    # pre-check above is only an early-exit for the common case.
    claim = ChallengeRewardClaim(
        user_id=current_user.id,
        challenge_id="daily_bonus",
        claim_date=today_start,
        claimed_at=clock.now,
        xp_reward=boosted_xp,
        gems_reward=bonus_gems,
    )
    try:
        async with db.begin_nested():
            db.add(claim)
            await db.flush()
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bonus already claimed today"
        )

    await record_xp_reward(
        db=db, user=current_user, source="daily_challenge",
        source_id=challenge_source_id(claim.challenge_id, today),
        amount=boosted_xp, source_detail=claim.challenge_id,
        base_amount=bonus_xp,
        multiplier=multiplier, clock=clock,
    )

    # Award gems
    await WalletCRUD.add_gems(
        db,
        current_user.id,
        bonus_gems,
        source="daily_bonus",
        description="All daily challenges completed!",
        commit=False,
    )

    await db.commit()
    await invalidate_reward_caches(current_user.id)

    return ApiResponse(
        success=True,
        message=f"Daily bonus claimed! +{boosted_xp} XP +{bonus_gems} gems",
        data={
            "xp_reward": boosted_xp,
            "gems_reward": bonus_gems,
            "claimed_at": claim.claimed_at.isoformat(),
        }
    )


@router.post("/daily/{challenge_id}/claim", response_model=ApiResponse[dict])
async def claim_challenge_reward(
    challenge_id: str,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Claim reward for a completed challenge.
    
    Requirements:
    - Challenge must be completed (progress >= target)
    - Reward can only be claimed once per day
    
    Rewards XP and gems (if any) to the user.
    """
    from app.services.item_effects_service import ItemEffectsService
    
    current_user = await lock_reward_user(db, current_user)
    clock = learner_clock(current_user)
    today = clock.today
    today_start = clock.bounds(today)[0]
    challenges = get_challenges_for_user(current_user.id, today)

    # Find the challenge
    challenge = next((c for c in challenges if c["id"] == challenge_id), None)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Challenge '{challenge_id}' not found"
        )
    
    # Check if already claimed
    existing_claim = await db.execute(
        select(ChallengeRewardClaim.id).where(
            ChallengeRewardClaim.user_id == current_user.id,
            ChallengeRewardClaim.challenge_id == challenge_id,
            _claimed_on(clock, today),
        ).limit(1)
    )
    if existing_claim.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reward already claimed today"
        )
    
    # Check progress
    current = await calculate_challenge_progress(db, current_user.id, challenge, today, clock)
    if current < challenge["target"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Challenge not completed. Progress: {current}/{challenge['target']}"
        )
    
    xp_reward = challenge["xp_reward"]
    gems_reward = challenge.get("gems_reward", 0)
    
    # Apply XP boost if active
    effects_service = ItemEffectsService(db)
    multiplier = await effects_service.get_xp_multiplier(current_user.id)
    boosted_xp = int(xp_reward * multiplier)

    claim = ChallengeRewardClaim(
        user_id=current_user.id,
        challenge_id=challenge_id,
        claim_date=today_start,
        claimed_at=clock.now,
        xp_reward=boosted_xp,
        gems_reward=gems_reward,
    )
    try:
        async with db.begin_nested():
            db.add(claim)
            await db.flush()
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reward already claimed today"
        )
    
    await record_xp_reward(
        db=db, user=current_user, source="daily_challenge",
        source_id=challenge_source_id(claim.challenge_id, today),
        amount=boosted_xp, source_detail=claim.challenge_id,
        base_amount=xp_reward,
        multiplier=multiplier, clock=clock,
    )

    # Award gems if any
    if gems_reward > 0:
        await WalletCRUD.add_gems(
            db,
            current_user.id,
            gems_reward,
            source="daily_challenge",
            description=f"Challenge completed: {challenge['title']}",
            commit=False,
        )
    
    await db.commit()
    await invalidate_reward_caches(current_user.id)
    
    # --- Check achievements after claiming challenge ---
    from app.services import check_achievements_for_user
    user_id = current_user.id
    try:
        async with db.begin_nested():
            await check_achievements_for_user(db, user_id, "daily_challenge", "xp_earned")
        await db.commit()
    except Exception:
        logging.getLogger(__name__).warning("Challenge achievement evaluation failed", exc_info=True)
        await db.rollback()
    await invalidate_reward_caches(user_id)
    
    message = f"Challenge completed! +{boosted_xp} XP"
    if multiplier > 1.0:
        message = f"Challenge completed! +{boosted_xp} XP ({xp_reward} × {multiplier}x boost)"
    if gems_reward > 0:
        message += f" +{gems_reward} gems"
    
    return ApiResponse(
        success=True,
        message=message,
        data={
            "challenge_id": challenge_id,
            "xp_reward": boosted_xp,
            "xp_base": xp_reward,
            "xp_multiplier": multiplier,
            "gems_reward": gems_reward,
            "claimed_at": claim.claimed_at.isoformat(),
        }
    )
