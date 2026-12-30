"""Private service-to-service learner-card route.

One aggregate snapshot of everything Lexi may need to answer "who am I,
where am I, what should I study next" — assembled in a single request so
ai-service never has to fan out across user/proficiency/course endpoints on
the chat hot path. ai-service caches the result, which is what makes this
CAG-shaped rather than RAG-shaped: the facts are preloaded into the prompt,
not retrieved per turn.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cefr import CEFR_LEVELS
from app.core.database import get_db
from app.models.course import Course
from app.models.proficiency import UserProficiencyProfile, UserSkillScore
from app.models.progress import Streak, UserCourseProgress
from app.models.user import User
from app.routes.learner_state import require_learner_state_service
from app.services import rec_policy
from app.services.cefr_level_service import level_verified
from app.services.course_discovery import discover_courses
from app.services.lessons_completed import count_completed_lessons
from app.services.proficiency_service import UNMEASURED_SKILLS, ProficiencyService
from app.services.rank_service import rank_proficiency_level
from app.services.recommendation_service import discovery_profile
from app.core.learner_time import learner_clock

router = APIRouter(prefix="/internal/learner-card", tags=["Internal Learner Card"])

_MAX_ENROLLED = 6
_MAX_SUGGESTED = 4


def _level_index(level: Any) -> int | None:
    """None for anything that is not a CEFR band.

    Older rows carry values like "beginner". Mapping those to A1 would let a
    course we know nothing about outrank one labelled at the learner's own
    level, so they sort last instead.
    """
    try:
        return CEFR_LEVELS.index(str(level).strip().upper())
    except ValueError:
        return None


@router.get("/{user_id}")
async def get_learner_card(
    user_id: str,
    _caller: str = Depends(require_learner_state_service),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, Any]:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid user_id")

    user = await db.scalar(select(User).where(User.id == uid))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user not found")

    profile = await db.scalar(
        select(UserProficiencyProfile).where(UserProficiencyProfile.user_id == uid)
    )
    assessed_level = rec_policy.working_level(profile.assessed_level if profile else None, user.level)

    skills: dict[str, dict[str, Any]] = {}
    overall_score = 0.0
    if profile is not None:
        rows = [
            row
            for row in await db.scalars(
                select(UserSkillScore).where(UserSkillScore.profile_id == profile.id)
            )
            if row.skill not in UNMEASURED_SKILLS
        ]
        overall_score = ProficiencyService.weighted_overall(
            {row.skill: float(row.score or 0.0) for row in rows}
        )
        for row in rows:
            skills[row.skill.value] = {
                "score": round(float(row.score or 0.0), 1),
                "level": row.estimated_level,
                "exercises": int(row.exercises_completed or 0),
            }

    streak = await db.scalar(select(Streak).where(Streak.user_id == uid))

    enrolled_rows = list(
        await db.execute(
            select(UserCourseProgress, Course)
            .join(Course, Course.id == UserCourseProgress.course_id)
            .where(UserCourseProgress.user_id == uid, Course.is_published.is_(True))
            .order_by(UserCourseProgress.last_activity_at.desc())
            .limit(_MAX_ENROLLED)
        )
    )
    enrolled = [
        {
            "course_id": str(course.id),
            "title": course.title,
            "level": course.level,
            "progress": round(float(progress.progress_percentage or 0.0), 1),
            "lessons_completed": int(progress.lessons_completed or 0),
            "total_lessons": int(course.total_lessons or 0),
        }
        for progress, course in enrolled_rows
    ]
    if rec_policy.enabled(uid):
        # Keep the chat path local: a nested AI ranking call would recurse into ai-service.
        candidates = await discover_courses(db, uid, await discovery_profile(db, uid), _MAX_SUGGESTED)
        suggested = [
            {"course_id": item["item_id"], "title": item["title"], "level": item["level"],
             "description": item["description"][:200],
             **{key: item["payload"][key] for key in ("thumbnail_url", "total_lessons", "estimated_duration")}}
            for item in candidates
        ]
    else:
        enrolled_query = select(UserCourseProgress.course_id).where(UserCourseProgress.user_id == uid)
        catalog = await db.scalars(
            select(Course)
            .where(Course.is_published.is_(True), Course.id.not_in(enrolled_query))
            .order_by(Course.created_at.desc()).limit(200)
        )
        learner_index = _level_index(assessed_level) or 0

        def _distance(course: Course) -> tuple[int, int, str]:
            index = _level_index(course.level)
            if index is None:
                return (len(CEFR_LEVELS), 0, course.title)
            return (abs(index - learner_index), index, course.title)

        suggested = [
            {"course_id": str(course.id), "title": course.title, "level": course.level,
             "description": (course.description or "")[:200], "thumbnail_url": course.thumbnail_url,
             "total_lessons": int(course.total_lessons or 0),
             "estimated_duration": int(course.estimated_duration or 0)}
            for course in sorted(catalog, key=_distance)[:_MAX_SUGGESTED]
        ]

    return {
        "user_id": str(uid),
        "display_name": user.display_name or user.username,
        "username": user.username,
        "native_language": user.native_language,
        "target_language": user.target_language,
        "member_since": user.created_at.date().isoformat() if user.created_at else None,
        "cefr_level": user.level,
        "assessed_level": assessed_level,
        # So Lexi can tell "you chose B2" from "you passed B2".
        "certified_level": rank_proficiency_level(user),
        "level_verified": level_verified(user),
        "overall_score": round(overall_score, 1),
        "goal": user.goal,
        "interest": user.interest,
        "onboarding_profile": user.onboarding_profile or None,
        "total_xp": int(user.total_xp or 0),
        "numeric_level": int(user.numeric_level or 1),
        "rank": user.rank,
        "streak_days": learner_clock(user).streak_days(streak.current_streak, streak.last_activity_date) if streak else 0,
        "lessons_completed": await count_completed_lessons(db, uid),
        "exercises_completed": int(profile.total_exercises_completed or 0) if profile else 0,
        "skills": skills,
        "enrolled_courses": enrolled,
        "suggested_courses": suggested,
    }
