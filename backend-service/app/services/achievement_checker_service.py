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
from sqlalchemy import select, func, and_, or_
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
from app.services.social_feed import publish_achievement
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


def _windows(achievement: Achievement) -> List[tuple[date, date]]:
    """The date ranges of a seasonal badge; a malformed one can never be earned."""
    try:
        ranges = (achievement.condition_data or {}).get("windows", [])
        return [(date.fromisoformat(start), date.fromisoformat(end)) for start, end in ranges]
    except (AttributeError, TypeError, ValueError):
        logger.error("Achievement %s has malformed windows", achievement.slug)
        return []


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
        user_stats = await self._get_user_stats(user_id, pending=pending_achievements)

        return await self._unlock_eligible(user_id, pending_achievements, user_stats)

    async def check_by_trigger(self, user_id: UUID, *triggers: str) -> List[Achievement]:
        """Check the achievements these triggers can unlock, measuring the learner once.

        A badge can pay XP that reaches the next XP or level badge, so those are checked again after one.
        """
        condition_types = {c for trigger in triggers for c in TRIGGER_CONDITIONS.get(trigger, [])}
        unlocked = await self._check_conditions(user_id, condition_types)
        if any(a.xp_reward > 0 for a in unlocked) and "xp_earned" in condition_types:
            unlocked += await self._check_conditions(user_id, set(TRIGGER_CONDITIONS["xp_earned"]))
        return unlocked

    async def _check_conditions(self, user_id: UUID, condition_types: set[str]) -> List[Achievement]:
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
            user_id, [a.condition_type for a in pending_achievements], pending_achievements
        )

        return await self._unlock_eligible(user_id, pending_achievements, user_stats)

    async def _unlock_eligible(
        self,
        user_id: UUID,
        pending_achievements: List[Achievement],
        user_stats: Dict[str, Any],
    ) -> List[Achievement]:
        """
        Unlock each earned achievement in its own savepoint, so a failure (a bad
        condition_data, a gems award) cannot roll back those already unlocked.
        Evaluating reads only `user_stats`, so a badge not earned costs no query.
        """
        newly_unlocked = []
        for achievement in pending_achievements:
            try:
                if not self._evaluate_condition(achievement, user_stats):
                    continue
                async with self.db.begin_nested():
                    if await self._unlock_achievement(user_id, achievement):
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
        condition_types: Optional[List[str]] = None,
        pending: Optional[List[Achievement]] = None,
    ) -> Dict[str, Any]:
        """What the given conditions (default: all) are judged on, in at most three queries.

        Conditions with no counter here (comeback, study time of day, grammar, culture, social…)
        have no recorder yet: they read as 0 and their badges are seeded with is_hidden=True.
        """

        def wanted(*names: str) -> bool:
            return condition_types is None or any(name in condition_types for name in names)

        def count(column, *where):
            return select(func.count(column)).where(*where).scalar_subquery()

        def value(column, owner):
            return select(column).where(owner == user_id).scalar_subquery()

        columns: Dict[str, Any] = {}
        if wanted("lesson_complete"):
            columns["lessons_completed"] = count(
                LessonCompletion.id, LessonCompletion.user_id == user_id, LessonCompletion.is_passed.is_(True)
            )
        if wanted("course_complete"):
            columns["courses_completed"] = count(
                UserCourseProgress.id,
                UserCourseProgress.user_id == user_id,
                UserCourseProgress.progress_percentage >= 100,
            )
        if wanted("perfect_score", "first_perfect"):
            columns["perfect_scores"] = count(
                LessonCompletion.id, LessonCompletion.user_id == user_id, LessonCompletion.best_score == 100
            )
        if wanted("quiz_complete"):
            columns["quiz_completed"] = count(LessonCompletion.id, LessonCompletion.user_id == user_id)
        for name, (source, detail) in _QUIZ_CONDITIONS.items():
            if wanted(name):
                columns[name] = count(
                    XPTransaction.id,
                    XPTransaction.user_id == user_id,
                    XPTransaction.source == source,
                    XPTransaction.source_detail == detail,
                )
        if wanted("mistake_reviewed"):
            columns["mistake_reviewed"] = count(
                MistakeNotebookEntry.id,
                MistakeNotebookEntry.user_id == user_id,
                MistakeNotebookEntry.review_count > 0,
            )
        if wanted("ielts_attempt"):
            columns["ielts_attempt"] = count(
                IeltsAttempt.id, IeltsAttempt.user_id == user_id, IeltsAttempt.status == "graded"
            )
        if wanted("certified_level"):
            columns["certified_level"] = value(User.certified_level, User.id)
        if wanted("reach_streak"):
            columns["current_streak"] = value(Streak.current_streak, Streak.user_id)
            columns["longest_streak"] = value(Streak.longest_streak, Streak.user_id)
        if wanted("vocab_mastered"):
            columns["vocab_mastered"] = count(
                UserVocabulary.id,
                UserVocabulary.user_id == user_id,
                UserVocabulary.status == VocabularyStatus.MASTERED,
            )
        if wanted("vocab_reviewed"):
            columns["vocab_reviewed"] = count(
                UserVocabulary.id, UserVocabulary.user_id == user_id, UserVocabulary.total_reviews > 0
            )
        if wanted("xp_earned", "numeric_level"):
            columns["total_xp"] = value(User.total_xp, User.id)
        if wanted("game_complete"):
            columns["games_completed"] = count(
                GameSession.id,
                GameSession.user_id == user_id,
                GameSession.completed_at.is_not(None),
                GameSession.xp_awarded.is_(True),
            )
        if wanted("voice_practice"):
            # Voice and pronunciation practice land here as attempts, one per recording.
            columns["voice_practices"] = (
                select(func.sum(SkillDailyStat.attempts))
                .where(SkillDailyStat.user_id == user_id, SkillDailyStat.skill == SkillType.SPEAKING)
                .scalar_subquery()
            )
        if wanted("daily_challenge_complete"):
            columns["daily_challenges_completed"] = count(
                ChallengeRewardClaim.id,
                ChallengeRewardClaim.user_id == user_id,
                ChallengeRewardClaim.challenge_id != "daily_bonus",
            )

        stats: Dict[str, Any] = {}
        if columns:
            row = (await self.db.execute(select(*(c.label(n) for n, c in columns.items())))).one()
            stats = {name: current or 0 for name, current in zip(columns, row)}
        if "certified_level" in stats:
            level = stats["certified_level"]
            stats["certified_level"] = CEFR_LEVELS.index(level) + 1 if level in CEFR_LEVELS else 0
        if "total_xp" in stats:
            # Match level-reward eligibility: the persisted numeric_level is a
            # projection, and may be stale after a repair or legacy XP import.
            known = row[list(columns).index("total_xp")] is not None
            stats["numeric_level"] = calculate_numeric_level(stats["total_xp"]) if known else 0

        content = {name: source for name, source in _CONTENT_CONDITIONS.items() if wanted(name)}
        if content:
            played = (
                await self.db.execute(
                    select(XPTransaction.source, XPTransaction.source_id).distinct().where(
                        XPTransaction.user_id == user_id,
                        XPTransaction.source.in_(content.values()),
                        XPTransaction.source_id.is_not(None),
                        XPTransaction.duration_seconds > 0,
                    )
                )
            ).all()
            for name, source in content.items():
                # Videos and episodes report one "<id>:<chunk>" row per 5 minutes
                # (episodes as "ep:<hash>:<chunk>"). An old episode award is a bare
                # feed guid, which may itself contain colons, so it stays whole.
                stats[name] = len({
                    i.rsplit(":", 1)[0] if source == "youtube" or i.startswith("ep:") else i
                    for s, i in played if s == source
                })

        windows = [w for a in pending or [] if a.condition_type == "study_in_window" for w in _windows(a)]
        if windows:
            stats["window_dates"] = set(
                await self.db.scalars(
                    select(DailyActivity.activity_date).where(
                        DailyActivity.user_id == user_id,
                        or_(*(DailyActivity.activity_date.between(start, end) for start, end in windows)),
                    )
                )
            )
        return stats

    def _evaluate_condition(
        self,
        achievement: Achievement,
        user_stats: Dict[str, Any]
    ) -> bool:
        """
        Evaluate if user meets the achievement condition.

        Returns True if condition is met, False otherwise.
        """
        condition_type = achievement.condition_type
        condition_value = achievement.condition_value or 0

        if condition_type == "study_in_window":
            days = user_stats.get("window_dates", ())
            return any(start <= day <= end for start, end in _windows(achievement) for day in days)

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

        publish_achievement(self.db, user_id, achievement)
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
    *triggers: str,
) -> List[Dict[str, Any]]:
    """
    Convenience function to check achievements and return serializable results.

    Args:
        db: Database session
        user_id: User UUID
        triggers: Trigger types (lesson_complete, streak_update, etc.), checked together

    Returns:
        List of dicts with unlocked achievement info
    """
    checker = AchievementCheckerService(db)
    unlocked = await checker.check_by_trigger(user_id, *triggers)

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
