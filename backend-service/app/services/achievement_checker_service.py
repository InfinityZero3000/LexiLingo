"""
Achievement Checker Service
Stateless service to evaluate and unlock achievements based on user actions.

This service checks achievement conditions and automatically unlocks badges
when conditions are met. It's designed to be called after specific user actions.
"""

from typing import List, Optional, Dict, Any
from uuid import UUID
from datetime import date, datetime, timezone
import logging
from fastapi import HTTPException, status
from sqlalchemy import select, func, and_, case, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gamification import Achievement, UserAchievement, ChallengeRewardClaim
from app.models.progress import UserCourseProgress, LessonCompletion, Streak, DailyActivity
from app.models.vocabulary import UserVocabulary, VocabularyStatus
from app.models.user import User
from app.models.games import GameSession, XPTransaction
from app.models.proficiency import SkillDailyStat, SkillType
from app.models.ielts import IeltsAttempt
from app.models.mistake import MistakeNotebookEntry
from app.services.cefr_level_service import CEFR_LEVELS
from app.services.level_service import calculate_numeric_level
from app.services.xp_service import (
    award_xp_transaction,
    invalidate_reward_caches,
)

logger = logging.getLogger(__name__)

# (source, source_detail) of the content quizzes counted per XP ledger row.
_QUIZ_CONDITIONS = {
    "news_quiz": ("news", "news_quiz"),
    "chapter_quiz": ("book", "chapter_quiz"),
}
_CONTENT_CONDITIONS = {"podcast_content": "podcast", "video_content": "youtube"}
_ACTIVITY_CONDITIONS = [
    *_QUIZ_CONDITIONS, *_CONTENT_CONDITIONS,
    "mistake_reviewed", "ielts_attempt", "certified_level", "study_in_window",
]

# Mapping of triggers to achievement condition types
TRIGGER_CONDITIONS = {
    # Content, mistakes, IELTS and level tests.
    "activity": [*_ACTIVITY_CONDITIONS, "xp_earned", "numeric_level"],
    "lesson_complete": [
        "lesson_complete", "xp_earned", "course_complete",
        "numeric_level", "speed_lesson",
        # Catch-up for learners who met these before the badge existed.
        *_ACTIVITY_CONDITIONS,
    ],
    "streak_update": ["reach_streak", "comeback"],
    "vocab_review": ["vocab_mastered", "vocab_reviewed"],
    "quiz_complete": ["perfect_score", "quiz_complete", "first_perfect"],
    "voice_practice": ["voice_practice"],
    "xp_earned": ["xp_earned", "numeric_level"],
    "study_session": ["study_time_night", "study_time_morning"],
    "grammar_complete": ["grammar_mastered"],
    "culture_complete": ["culture_lesson"],
    "writing_complete": ["writing_complete"],
    "listening_complete": ["listening_complete"],
    "social_action": ["social_interaction", "help_others"],
    "chat_complete": ["chat_complete"],
    "daily_challenge": ["daily_challenge_complete"],
    "game_complete": [
        "game_complete",
        "xp_earned",
        "numeric_level",
        "reach_streak",
    ],
}


class AchievementCheckerService:
    """
    Service to check and unlock achievements.

    Usage:
        checker = AchievementCheckerService(db)
        newly_unlocked = await checker.check_by_trigger(user_id, "lesson_complete")
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def check_all(self, user_id: UUID) -> List[Achievement]:
        """
        Check all achievements for a user.
        Returns list of newly unlocked achievements.

        Use sparingly as this checks ALL conditions.
        Prefer check_by_trigger() for better performance.
        """
        # Get all achievements not yet unlocked by user
        result = await self.db.execute(
            select(Achievement).where(
                ~select(UserAchievement.id).where(
                    UserAchievement.user_id == user_id,
                    UserAchievement.achievement_id == Achievement.id,
                ).exists()
            )
        )
        pending_achievements = list(result.scalars().all())

        # Get user stats once for all evaluations
        user_stats = await self._get_user_stats(user_id)

        return await self._unlock_eligible(user_id, pending_achievements, user_stats)

    async def check_by_trigger(self, user_id: UUID, trigger: str) -> List[Achievement]:
        """
        Check only achievements related to a specific trigger.
        More efficient than check_all().

        Args:
            user_id: User UUID
            trigger: One of "lesson_complete", "streak_update", "vocab_review",
                     "quiz_complete", "voice_practice", "xp_earned"

        Returns:
            List of newly unlocked achievements
        """
        condition_types = TRIGGER_CONDITIONS.get(trigger, [])
        if not condition_types:
            return []

        # Get pending achievements of relevant types
        result = await self.db.execute(
            select(Achievement).where(
                and_(
                    ~select(UserAchievement.id).where(
                        UserAchievement.user_id == user_id,
                        UserAchievement.achievement_id == Achievement.id,
                    ).exists(),
                    Achievement.condition_type.in_(condition_types)
                )
            )
        )
        pending_achievements = list(result.scalars().all())

        if not pending_achievements:
            return []

        # Only measure what can still unlock: this runs on every lesson and XP award.
        user_stats = await self._get_user_stats(
            user_id, [a.condition_type for a in pending_achievements]
        )

        return await self._unlock_eligible(user_id, pending_achievements, user_stats)

    async def _unlock_eligible(
        self,
        user_id: UUID,
        pending_achievements: List[Achievement],
        user_stats: Dict[str, Any],
    ) -> List[Achievement]:
        """
        Evaluate and unlock each achievement in its own savepoint, so a bug
        evaluating/unlocking one (bad condition_data, a gems-award failure)
        can't roll back achievements already unlocked earlier in this same
        batch — callers may also wrap the whole call in their own
        savepoint/try-except for defense-in-depth, but without this
        per-item isolation that outer rollback would discard every
        achievement unlocked before the failing one.
        """
        newly_unlocked = []
        for achievement in pending_achievements:
            try:
                async with self.db.begin_nested():
                    if await self._evaluate_condition(user_id, achievement, user_stats):
                        unlocked = await self._unlock_achievement(user_id, achievement)
                        if unlocked:
                            newly_unlocked.append(achievement)
            except Exception as e:
                logger.error(
                    "Achievement %s check failed for user %s: %s",
                    achievement.id, user_id, e, exc_info=True,
                )
        return newly_unlocked

    async def _get_user_stats(
        self,
        user_id: UUID,
        condition_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Fetch user statistics needed for achievement evaluation.
        Only fetches stats relevant to the condition_types if provided.
        """
        stats = {}

        # Determine which stats to fetch
        fetch_all = condition_types is None
        need_lessons = fetch_all or "lesson_complete" in condition_types or "course_complete" in condition_types
        need_streak = fetch_all or "reach_streak" in condition_types or "comeback" in condition_types
        need_vocab = fetch_all or "vocab_mastered" in condition_types or "vocab_reviewed" in condition_types
        need_xp = fetch_all or "xp_earned" in condition_types or "numeric_level" in condition_types
        need_quiz = fetch_all or "perfect_score" in condition_types or "quiz_complete" in condition_types or "first_perfect" in condition_types
        need_voice = fetch_all or "voice_practice" in condition_types
        need_level = fetch_all or "numeric_level" in condition_types
        need_time = fetch_all or "study_time_night" in condition_types or "study_time_morning" in condition_types or "speed_lesson" in condition_types
        need_skills = fetch_all or any(ct in (condition_types or []) for ct in ["grammar_mastered", "culture_lesson", "writing_complete", "listening_complete"])
        need_social = fetch_all or any(ct in (condition_types or []) for ct in ["social_interaction", "chat_complete", "help_others"])
        need_challenges = fetch_all or "daily_challenge_complete" in condition_types
        need_games = fetch_all or "game_complete" in condition_types

        if need_lessons or need_quiz:
            result = await self.db.execute(
                select(
                    func.count(case((LessonCompletion.is_passed.is_(True), LessonCompletion.id))),
                    func.count(case((LessonCompletion.best_score == 100, LessonCompletion.id))),
                    func.count(LessonCompletion.id),
                ).where(LessonCompletion.user_id == user_id)
            )
            passed, perfect, completed = result.one()
            if need_lessons:
                stats["lessons_completed"] = passed or 0
            if need_quiz:
                stats["perfect_scores"] = perfect or 0
                stats["quiz_completed"] = completed or 0

        if need_lessons:
            # Count completed courses (progress_percentage >= 100)
            result = await self.db.execute(
                select(func.count(UserCourseProgress.id)).where(
                    and_(
                        UserCourseProgress.user_id == user_id,
                        UserCourseProgress.progress_percentage >= 100
                    )
                )
            )
            stats["courses_completed"] = result.scalar() or 0

        def wanted(condition_type: str) -> bool:
            return fetch_all or condition_type in condition_types

        for name, (source, detail) in _QUIZ_CONDITIONS.items():
            if wanted(name):
                stats[name] = await self.db.scalar(
                    select(func.count(XPTransaction.id)).where(
                        XPTransaction.user_id == user_id,
                        XPTransaction.source == source,
                        XPTransaction.source_detail == detail,
                    )
                ) or 0

        for name, source in _CONTENT_CONDITIONS.items():
            if wanted(name):
                ids = (
                    await self.db.scalars(
                        select(XPTransaction.source_id).distinct().where(
                            XPTransaction.user_id == user_id,
                            XPTransaction.source == source,
                            XPTransaction.source_id.is_not(None),
                            XPTransaction.duration_seconds > 0,
                        )
                    )
                ).all()
                # Videos and episodes report one "<id>:<chunk>" row per 5 minutes
                # (episodes as "ep:<hash>:<chunk>"). An old episode award is a bare
                # feed guid, which may itself contain colons, so it stays whole.
                ids = {
                    i.rsplit(":", 1)[0] if source == "youtube" or i.startswith("ep:") else i
                    for i in ids
                }
                stats[name] = len(ids)

        if wanted("mistake_reviewed"):
            stats["mistake_reviewed"] = await self.db.scalar(
                select(func.count(MistakeNotebookEntry.id)).where(
                    MistakeNotebookEntry.user_id == user_id,
                    MistakeNotebookEntry.review_count > 0,
                )
            ) or 0

        if wanted("ielts_attempt"):
            stats["ielts_attempt"] = await self.db.scalar(
                select(func.count(IeltsAttempt.id)).where(
                    IeltsAttempt.user_id == user_id,
                    IeltsAttempt.status == "graded",
                )
            ) or 0

        if wanted("certified_level"):
            level = await self.db.scalar(select(User.certified_level).where(User.id == user_id))
            stats["certified_level"] = CEFR_LEVELS.index(level) + 1 if level in CEFR_LEVELS else 0

        # Fetch streak from Streak model
        if need_streak:
            result = await self.db.execute(
                select(Streak.current_streak, Streak.longest_streak).where(Streak.user_id == user_id)
            )
            row = result.first()
            if row:
                stats["current_streak"] = row[0] or 0
                stats["longest_streak"] = row[1] or 0
            else:
                stats["current_streak"] = 0
                stats["longest_streak"] = 0

        # Fetch vocabulary mastered
        if need_vocab:
            # Count words with status MASTERED
            result = await self.db.execute(
                select(func.count(UserVocabulary.id)).where(
                    and_(
                        UserVocabulary.user_id == user_id,
                        UserVocabulary.status == VocabularyStatus.MASTERED
                    )
                )
            )
            stats["vocab_mastered"] = result.scalar() or 0

            # Count total reviewed
            result = await self.db.execute(
                select(func.count(UserVocabulary.id)).where(
                    and_(
                        UserVocabulary.user_id == user_id,
                        UserVocabulary.total_reviews > 0
                    )
                )
            )
            stats["vocab_reviewed"] = result.scalar() or 0

        if need_xp or need_level:
            # Match level-reward eligibility: the persisted numeric_level is a
            # projection, and may be stale after a repair or legacy XP import.
            row = (await self.db.execute(
                select(User.total_xp).where(User.id == user_id)
            )).first()
            total_xp = row[0] if row else None
            if need_xp:
                stats["total_xp"] = total_xp or 0
            if need_level:
                stats["numeric_level"] = (
                    calculate_numeric_level(total_xp) if total_xp is not None else 0
                )

        if need_games:
            result = await self.db.execute(
                select(func.count(GameSession.id)).where(
                    and_(
                        GameSession.user_id == user_id,
                        GameSession.completed_at.is_not(None),
                        GameSession.xp_awarded.is_(True),
                    )
                )
            )
            stats["games_completed"] = result.scalar() or 0

        # Fetch voice practice count.
        #
        # Voice practice and pronunciation assessment post one speaking result
        # per attempt through SkillEventRecorder, which the proficiency engine
        # rolls up into SkillDailyStat. This was hardcoded to 0, so the seeded
        # `voice_beginner` (10) and `voice_talent` (100) achievements were
        # visible and permanently unreachable.
        if need_voice:
            result = await self.db.execute(
                select(func.coalesce(func.sum(SkillDailyStat.attempts), 0)).where(
                    and_(
                        SkillDailyStat.user_id == user_id,
                        SkillDailyStat.skill == SkillType.SPEAKING,
                    )
                )
            )
            stats["voice_practices"] = int(result.scalar() or 0)

        # Fetch time-based study stats from DailyActivity
        #
        # Unimplemented — needs hour-of-day / lesson-duration tracking that
        # doesn't exist yet. The achievements that key on these
        # (night_owl, early_bird, speed_demon) are seeded with
        # is_hidden=True for exactly this reason; un-hide them in
        # scripts/backfill_achievements.py once this is built.
        if need_time:
            stats["night_study_sessions"] = 0
            stats["morning_study_sessions"] = 0
            stats["speed_lessons"] = 0

        # Fetch skill-based stats (grammar, culture, writing, listening)
        #
        # Unimplemented — needs lessons tagged by category, which doesn't
        # exist yet. grammar_guardian / culture_explorer / writing_wizard /
        # listening_legend are seeded with is_hidden=True for exactly this
        # reason; un-hide them once this is built.
        if need_skills:
            stats["grammar_mastered"] = 0
            stats["culture_lessons"] = 0
            stats["writing_completed"] = 0
            stats["listening_completed"] = 0

        # Fetch social stats
        #
        # Unimplemented — no route records a social interaction, chat
        # completion, or "helped another learner" event yet. social_butterfly
        # / conversation_champion / feedback_friend are seeded with
        # is_hidden=True for exactly this reason; un-hide them once this is
        # built.
        if need_social:
            stats["social_interactions"] = 0
            stats["chats_completed"] = 0
            stats["help_others_count"] = 0

        # Fetch daily challenge completions
        if need_challenges:
            result = await self.db.execute(
                select(func.count(ChallengeRewardClaim.id)).where(
                    and_(
                        ChallengeRewardClaim.user_id == user_id,
                        ChallengeRewardClaim.challenge_id != "daily_bonus"
                    )
                )
            )
            stats["daily_challenges_completed"] = result.scalar() or 0

        return stats

    async def _evaluate_condition(
        self,
        user_id: UUID,
        achievement: Achievement,
        user_stats: Dict[str, Any]
    ) -> bool:
        """
        Evaluate if user meets the achievement condition.

        Returns True if condition is met, False otherwise.
        """
        condition_type = achievement.condition_type
        condition_value = achievement.condition_value or 0
        condition_data = achievement.condition_data or {}

        if condition_type == "study_in_window":
            windows = [
                DailyActivity.activity_date.between(
                    date.fromisoformat(start), date.fromisoformat(end)
                )
                for start, end in condition_data.get("windows", [])
            ]
            return bool(windows) and await self.db.scalar(
                select(DailyActivity.id)
                .where(DailyActivity.user_id == user_id, or_(*windows))
                .limit(1)
            ) is not None

        # Map condition types to stat checks
        condition_evaluators = {
            "lesson_complete": lambda: user_stats.get("lessons_completed", 0) >= condition_value,
            "reach_streak": lambda: max(
                user_stats.get("current_streak", 0),
                user_stats.get("longest_streak", 0)
            ) >= condition_value,
            "vocab_mastered": lambda: user_stats.get("vocab_mastered", 0) >= condition_value,
            "vocab_reviewed": lambda: user_stats.get("vocab_reviewed", 0) >= condition_value,
            "xp_earned": lambda: user_stats.get("total_xp", 0) >= condition_value,
            "perfect_score": lambda: user_stats.get("perfect_scores", 0) >= condition_value,
            "quiz_complete": lambda: user_stats.get("quiz_completed", 0) >= condition_value,
            "voice_practice": lambda: user_stats.get("voice_practices", 0) >= condition_value,
            "course_complete": lambda: user_stats.get("courses_completed", 0) >= condition_value,
            # ---- New condition evaluators ----
            "numeric_level": lambda: user_stats.get("numeric_level", 0) >= condition_value,
            "study_time_night": lambda: user_stats.get("night_study_sessions", 0) >= condition_value,
            "study_time_morning": lambda: user_stats.get("morning_study_sessions", 0) >= condition_value,
            "speed_lesson": lambda: user_stats.get("speed_lessons", 0) >= condition_value,
            "first_perfect": lambda: user_stats.get("perfect_scores", 0) >= 1 and condition_value <= 1,
            "grammar_mastered": lambda: user_stats.get("grammar_mastered", 0) >= condition_value,
            "culture_lesson": lambda: user_stats.get("culture_lessons", 0) >= condition_value,
            "writing_complete": lambda: user_stats.get("writing_completed", 0) >= condition_value,
            "listening_complete": lambda: user_stats.get("listening_completed", 0) >= condition_value,
            "social_interaction": lambda: user_stats.get("social_interactions", 0) >= condition_value,
            "chat_complete": lambda: user_stats.get("chats_completed", 0) >= condition_value,
            "help_others": lambda: user_stats.get("help_others_count", 0) >= condition_value,
            "daily_challenge_complete": lambda: user_stats.get("daily_challenges_completed", 0) >= condition_value,
            "game_complete": lambda: user_stats.get("games_completed", 0) >= condition_value,
            # Never implemented — no route detects "returned after a break".
            # Hardcoded False rather than an exception so an achievement with
            # this condition_type fails safe (never unlocks) instead of
            # crashing the batch it's evaluated in. Kept hidden in the seed
            # data for the same reason.
            "comeback": lambda: False,
            **{
                name: (lambda name=name: user_stats.get(name, 0) >= condition_value)
                for name in _ACTIVITY_CONDITIONS
                if name != "study_in_window"
            },
        }

        evaluator = condition_evaluators.get(condition_type)
        if evaluator:
            return evaluator()

        # Unknown condition type - log warning and return False
        logger.warning("Unknown achievement condition type: %s", condition_type)
        return False

    async def _unlock_achievement(
        self,
        user_id: UUID,
        achievement: Achievement
    ) -> Optional[UserAchievement]:
        """
        Unlock achievement for user (idempotent).
        Also awards gems if configured.

        Uses flush + IntegrityError to safely handle race conditions
        where two concurrent requests try to unlock the same achievement.

        Returns UserAchievement if newly unlocked, None if already had.
        """
        user_achievement: Optional[UserAchievement] = None
        try:
            # Isolate insert conflicts without rolling back outer request work.
            async with self.db.begin_nested():
                user_achievement = UserAchievement(
                    user_id=user_id,
                    achievement_id=achievement.id,
                    unlocked_at=datetime.now(timezone.utc)
                )
                self.db.add(user_achievement)
                await self.db.flush()
        except IntegrityError:
            # Another request already unlocked this — safe to ignore.
            return None

        if achievement.xp_reward > 0:
            await self._award_xp(user_id, achievement)

        # Award gems (if configured)
        if achievement.gems_reward > 0:
            from app.crud.gamification import WalletCRUD
            await WalletCRUD.add_gems(
                self.db,
                user_id,
                achievement.gems_reward,
                source="achievement",
                description=f"Unlocked: {achievement.name}",
                commit=False,
            )

        return user_achievement


    async def _award_xp(self, user_id: UUID, achievement: Achievement) -> None:
        """Pay the advertised XP exactly (an uncapped source)."""
        user = await self.db.get(User, user_id)
        if user is None:
            return

        try:
            await award_xp_transaction(
                db=self.db,
                user=user,
                source="achievement",
                base_xp=achievement.xp_reward,
                source_id=str(achievement.id),
                source_detail=achievement.slug,
                commit=False,
            )
        except HTTPException as error:
            if error.status_code != status.HTTP_409_CONFLICT:
                raise


# ============================================================================
# Helper function for easy use in routes
# ============================================================================

async def check_achievements_for_user(
    db: AsyncSession,
    user_id: UUID,
    trigger: str
) -> List[Dict[str, Any]]:
    """
    Convenience function to check achievements and return serializable results.

    Args:
        db: Database session
        user_id: User UUID
        trigger: Trigger type (lesson_complete, streak_update, etc.)

    Returns:
        List of dicts with unlocked achievement info
    """
    checker = AchievementCheckerService(db)
    unlocked = await checker.check_by_trigger(user_id, trigger)

    return [
        {
            "id": str(a.id),
            "slug": a.slug,
            "name": a.name,
            "description": a.description,
            "badge_icon": a.badge_icon,
            "badge_color": a.badge_color,
            "category": a.category,
            "rarity": a.rarity,
            "xp_reward": a.xp_reward,
            "gems_reward": a.gems_reward,
        }
        for a in unlocked
    ]


async def unlock_after_activity(db: AsyncSession, user_id: UUID) -> None:
    """Best-effort unlock after content, review and test activity.

    Call after the route's own commit; this commits only what it unlocked.
    """
    try:
        async with db.begin_nested():
            unlocked = await check_achievements_for_user(db, user_id, "activity")
        if unlocked:
            await db.commit()
            await invalidate_reward_caches(user_id)
    except Exception as error:
        logger.warning("Achievement check error: %s", error)
