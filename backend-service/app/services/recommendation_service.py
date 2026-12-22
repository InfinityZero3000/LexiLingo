"""Profile and candidate generation for the recommender.

backend-service owns every source of truth the recommender reads, so candidate
generation happens here in SQL; ranking happens in ai-service (RecGraph).
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import bindparam, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.redis import get_redis
from app.crud.course import LessonCRUD
from app.crud.vocabulary import _public_condition, _reviewable_conditions, _vocab_concept_id, vocabulary_crud
from app.models.course import Course, Lesson, Unit
from app.models.learner_state import LearnerConceptState, LearnerStateProfile
from app.models.proficiency import SkillType, UserProficiencyProfile, UserSkillScore
from app.models.progress import UserCourseProgress
from app.models.user import User
from app.models.vocabulary import UserVocabulary, VocabularyItem, VocabularyReview
from app.core.youtube_catalog import CURATED_CHANNELS
from app.services import rec_policy
from app.services.cefr_level_service import CEFR_LEVELS, level_index
from app.services.concept_ids import canonical_concept_id
from app.services.course_discovery import discover_courses
from app.services.feature_processor import (
    INSIGHTS_CACHE_PREFIX,
    INSIGHTS_CACHE_TTL_SECONDS,
    compute_insights,
)
from app.services.learner_state import get_due_concepts_for_user
from app.services.lesson_unlock import completion_ids, playable_in_order, sequence_locked_ids
from app.services.proficiency_service import UNMEASURED_SKILLS
from app.services.vocabulary_catalog_policy import normalize_all_tags

logger = logging.getLogger(__name__)

CANDIDATES_PER_TYPE = 40

# Bumped by app.routes.product_events on every content_interaction batch —
# a separate counter from LearnerStateProfile.state_epoch so browsing doesn't
# also invalidate TraceCAG's chat cache, which keys off the same epoch.
INTERACTION_EPOCH_PREFIX = "rec:interaction_epoch:"


async def get_interaction_epoch(user_id: uuid.UUID) -> int:
    try:
        client = await get_redis()
        if client is None:
            return 0
        value = await client.get(f"{INTERACTION_EPOCH_PREFIX}{user_id}")
        return int(value) if value else 0
    except Exception as exc:  # cache must never fail the request
        logger.warning("interaction epoch read failed: %s", exc)
        return 0


async def get_assessed_level(db: AsyncSession, user_id: uuid.UUID) -> str:
    row = (
        await db.execute(
            select(UserProficiencyProfile.assessed_level, User.level)
            .select_from(User)
            .outerjoin(UserProficiencyProfile, UserProficiencyProfile.user_id == User.id)
            .where(User.id == user_id)
        )
    ).first()
    return rec_policy.working_level(*row) if row else "A1"


_LEARNER = (
    select(
        User.level,
        User.certified_level,
        User.onboarding_profile,
        User.goal,
        User.interest,
        User.target_language,
        UserProficiencyProfile.assessed_level,
        UserProficiencyProfile.id.label("profile_id"),
        LearnerStateProfile.state_epoch,
    )
    .select_from(User)
    .outerjoin(UserProficiencyProfile, UserProficiencyProfile.user_id == User.id)
    .outerjoin(LearnerStateProfile, LearnerStateProfile.user_id == User.id)
    .where(User.id == bindparam("learner_id"))
)

_CHALLENGE_GRADES = (
    select(VocabularyReview.quality)
    .join(UserVocabulary, UserVocabulary.id == VocabularyReview.user_vocabulary_id)
    .join(VocabularyItem, VocabularyItem.id == UserVocabulary.vocabulary_id)
    .where(
        UserVocabulary.user_id == bindparam("learner_id"),
        VocabularyItem.difficulty_level == bindparam("challenge_level"),
    )
    .order_by(VocabularyReview.reviewed_at.desc(), VocabularyReview.id.desc())
    .limit(20)
)


async def discovery_profile(db: AsyncSession, user_id: uuid.UUID, *, adapt: bool = True) -> dict:
    user = (await db.execute(_LEARNER, {"learner_id": user_id})).one()
    level = rec_policy.working_level(user.assessed_level, user.level)
    onboarding = user.onboarding_profile or {}
    weak = []
    if user.profile_id:
        skills = await db.scalars(
            select(UserSkillScore.skill)
            .where(
                UserSkillScore.profile_id == user.profile_id,
                UserSkillScore.skill.notin_([SkillType(s.value) for s in UNMEASURED_SKILLS]),
                UserSkillScore.exercises_completed > 0,
            )
            .order_by(UserSkillScore.score, UserSkillScore.skill)
            .limit(2)
        )
        weak = [skill.value for skill in skills]
    goal = (user.goal or "").lower()
    index = level_index(level)
    adaptive = "balanced"
    if adapt and index < len(CEFR_LEVELS) - 1:
        # Only actual graded reviews of the challenge band count as readiness.
        grades = list(
            await db.scalars(
                _CHALLENGE_GRADES,
                {"learner_id": user_id, "challenge_level": CEFR_LEVELS[index + 1]},
            )
        )
        if len(grades) == 20:
            hits = sum(quality >= 3 for quality in grades)
            adaptive = "harder" if hits >= 16 else "easier" if hits < 10 else "balanced"
    return {
        "level": level,
        "certified_level": user.certified_level,
        "state_epoch": user.state_epoch or 0,
        "language": user.target_language or "en",
        "goal": goal,
        "weak_skills": list(dict.fromkeys(weak + (onboarding.get("priority_skills") or []))),
        "interests": sorted(
            set(onboarding.get("interests") or []) | ({user.interest} if user.interest else set())
        ),
        "daily_minutes": onboarding.get("daily_minutes") or 15,
        "adaptive": adaptive,
        "allow_stretch": adaptive == "harder"
        and goal in {"ielts", "exam", "academic", "advanced", "test_prep"},
    }


async def _read_cached_insights(user_id: uuid.UUID) -> dict[str, Any] | None:
    """The Event Worker (app.tasks.event_worker) writes here after draining
    the content_interaction stream. A miss means either a first-time user or
    the worker hasn't caught up yet — the caller recomputes synchronously."""
    try:
        client = await get_redis()
        if client is None:
            return None
        raw = await client.get(f"{INSIGHTS_CACHE_PREFIX}{user_id}")
        return json.loads(raw) if raw else None
    except Exception as exc:  # cache must never fail the request
        logger.warning("insights cache read failed: %s", exc)
        return None


async def _write_cached_insights(user_id: uuid.UUID, insights: dict[str, Any]) -> None:
    """Write-through on a synchronous recompute, so a burst of requests for
    the same cold user doesn't each hit Postgres again before the worker
    would have caught up anyway."""
    try:
        client = await get_redis()
        if client is None:
            return
        await client.setex(
            f"{INSIGHTS_CACHE_PREFIX}{user_id}",
            INSIGHTS_CACHE_TTL_SECONDS,
            json.dumps(insights),
        )
    except Exception as exc:
        logger.warning("insights cache write failed: %s", exc)


async def build_profile(
    db: AsyncSession, user_id: uuid.UUID, *, include_due: bool = True
) -> dict[str, Any]:
    learner = await discovery_profile(db, user_id, adapt=rec_policy.enabled(user_id))
    level = learner["level"]
    due = await get_due_concepts_for_user(db, user_id) if include_due else []

    insights = await _read_cached_insights(user_id)
    if insights is None:
        insights = await compute_insights(db, user_id, level=level)
        await _write_cached_insights(user_id, insights)

    return {
        **learner,
        # `mastery` is filled in by attach_mastery() once candidates are known
        # — see the note there for why it is not loaded here.
        "mastery": {},
        "due_concepts": [row.concept_id for row in due],
        "interaction_epoch": await get_interaction_epoch(user_id),
        "required_types": ["course", "lesson", "vocab", "video"],
        **insights,
    }


async def attach_mastery(
    db: AsyncSession,
    user_id: uuid.UUID,
    profile: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Load mastery for the concepts these candidates actually reference.

    LearnerConceptState is never pruned — it is the FSRS schedule — so a
    long-running learner accumulates thousands of rows. The ranker only ever
    looks up the concept_ids carried by the candidates in front of it
    (scoring.mastery_gap), so loading the whole table meant fetching and
    shipping thousands of entries to use a couple hundred.
    """
    concept_ids = {
        concept_id
        for candidate in candidates
        for concept_id in (candidate.get("concept_ids") or [])
    }
    if not concept_ids:
        return profile

    rows = await db.scalars(
        select(LearnerConceptState).where(
            LearnerConceptState.user_id == user_id,
            LearnerConceptState.concept_id.in_(concept_ids),
        )
    )
    profile["mastery"] = {row.concept_id: row.mastery_probability for row in rows}
    return profile


async def build_candidates(
    db: AsyncSession, user_id: uuid.UUID, profile: dict[str, Any], surface: str = "home"
) -> list[dict[str, Any]]:
    if profile.get("strategy_version") != rec_policy.VERSION:
        return [
            *await _legacy_course_candidates(db, user_id),
            *await _lesson_candidates(db, user_id),
            *await _legacy_vocab_candidates(db, user_id, profile),
            *_video_candidates(),
        ]
    result = []
    if surface in ("home", "practice"):
        result.extend(await _lesson_candidates(db, user_id, profile))
    if surface in ("home", "course"):
        result.extend(await discover_courses(db, user_id, profile))
    if surface in ("home", "vocab"):
        from app.services.vocabulary_discovery import fresh_vocabulary

        if surface == "home":
            due = await vocabulary_crud.get_due_vocabulary(db, user_id=user_id, limit=1)
            result.extend(_word_item(row.vocabulary, True) for row in due)
        words = await fresh_vocabulary(db, user_id, profile, limit=CANDIDATES_PER_TYPE)
        result.extend(_word_item(item, False) for item in words)
    if surface in ("home", "video"):
        result.extend(_video_candidates())
    for item in result:
        item["payload"].update(rec_policy.signals(profile, item["tags"], item.get("skill")))
    return result


async def _legacy_course_candidates(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    # There is no is_completed flag on an enrolment — progress_percentage is
    # the only completion signal this table carries.
    finished = set(
        await db.scalars(
            select(UserCourseProgress.course_id).where(
                UserCourseProgress.user_id == user_id,
                UserCourseProgress.progress_percentage >= 100.0,
            )
        )
    )
    courses = list(
        await db.scalars(
            select(Course)
            .where(Course.is_published.is_(True))
            .order_by(Course.created_at.desc())
            .limit(CANDIDATES_PER_TYPE * 2)
        )
    )
    return [
        {
            "item_id": str(course.id),
            "item_type": "course",
            "title": course.title,
            "description": course.description or "",
            "topic": _first_tag(course.tags),
            "level": course.level,
            "skill": course.skill,
            "tags": _as_tags(course.tags),
            "concept_ids": [],
            "payload": {"thumbnail_url": course.thumbnail_url},
        }
        for course in courses
        if course.id not in finished
    ][:CANDIDATES_PER_TYPE]


MAX_LESSON_CONCEPTS = 12


def lesson_concept_ids(lesson: Lesson) -> list[str]:
    """Concepts a lesson's exercises test, so mastery and due reviews can rank it."""
    exercises = (
        (lesson.content or {}).get("exercises") if isinstance(lesson.content, dict) else None
    )
    seen: dict[str, None] = {}
    for exercise in exercises or []:
        raw = exercise.get("concept_id") if isinstance(exercise, dict) else None
        if isinstance(raw, str) and raw.strip():
            seen.setdefault(canonical_concept_id(raw), None)
    return list(seen)[:MAX_LESSON_CONCEPTS]


async def _lesson_candidates(
    db: AsyncSession, user_id: uuid.UUID, profile: dict | None = None
) -> list[dict[str, Any]]:
    query = (
        select(UserCourseProgress.course_id, Course.level, UserCourseProgress.progress_percentage)
        .join(Course, Course.id == UserCourseProgress.course_id)
        .where(
            UserCourseProgress.user_id == user_id,
            Course.is_published.is_(True),
            UserCourseProgress.progress_percentage < 100,
        )
        .order_by(
            (UserCourseProgress.progress_percentage > 0).desc(),
            UserCourseProgress.last_activity_at.desc(),
            Course.id,
        )
    )
    if profile:
        query = query.where(Course.language == profile["language"])
    enrolled = {cid: (level, progress) for cid, level, progress in await db.execute(query)}
    if not enrolled:
        return []

    units = list(
        await db.scalars(
            select(Unit)
            .join(Course, Course.id == Unit.course_id)
            .options(selectinload(Unit.lessons))
            .where(Unit.course_id.in_(list(enrolled)), Course.is_published.is_(True))
        )
    )
    by_course: dict[uuid.UUID, list[Unit]] = {}
    for unit in units:
        by_course.setdefault(unit.course_id, []).append(unit)
    ordered_by_course = {
        course_id: playable_in_order(course_units) for course_id, course_units in by_course.items()
    }
    passed = await LessonCRUD.get_completed_lesson_ids(
        db,
        user_id,
        completion_ids(row for ordered in ordered_by_course.values() for row in ordered),
    )

    open_lessons: list[Lesson] = []
    for cid in enrolled:
        ordered = ordered_by_course.get(cid, [])
        locked = sequence_locked_ids(ordered, passed)
        open_lessons.extend(row for row in ordered if row.id not in passed and row.id not in locked)
    return [
        {
            "item_id": str(lesson.id),
            "item_type": "lesson",
            "title": lesson.title,
            "description": lesson.description or "",
            "topic": None,
            "level": enrolled[lesson.course_id][0],
            "skill": lesson.skill,
            "tags": [],
            "concept_ids": lesson_concept_ids(lesson),
            "payload": {
                "course_id": str(lesson.course_id),
                "progress_fit": 1.0 if enrolled[lesson.course_id][1] > 0 else 0.5,
            },
        }
        for lesson in open_lessons[:CANDIDATES_PER_TYPE]
    ]


async def _legacy_vocab_candidates(
    db: AsyncSession, user_id: uuid.UUID, profile: dict[str, Any]
) -> list[dict[str, Any]]:
    # Share the review queue's eligibility and ordering, including archived
    # and placeholder filtering. An IN query alone loses the due-date order.
    due_rows = await vocabulary_crud.get_due_vocabulary(
        db, user_id=user_id, limit=CANDIDATES_PER_TYPE
    )
    due_ids = {row.vocabulary_id for row in due_rows}
    items = [row.vocabulary for row in due_rows]

    if len(items) < CANDIDATES_PER_TYPE:
        known = set(
            await db.scalars(
                select(UserVocabulary.vocabulary_id).where(UserVocabulary.user_id == user_id)
            )
        )
        fresh = list(
            await db.scalars(
                select(VocabularyItem)
                .where(
                    VocabularyItem.difficulty_level == profile.get("level", "A1"),
                    *_reviewable_conditions(),
                    _public_condition(),
                )
                .limit(CANDIDATES_PER_TYPE * 2)
            )
        )
        items += [item for item in fresh if item.id not in known]

    return [_word_item(item, item.id in due_ids) for item in items[:CANDIDATES_PER_TYPE]]


def _word_item(item: VocabularyItem, due: bool) -> dict:
    raw = item.tags
    if isinstance(raw, dict):
        raw = {key: val for key, val in raw.items() if key != "source"}
    tags = normalize_all_tags(raw)
    return {
        "item_id": str(item.id),
        "item_type": "vocab",
        "title": item.word,
        "description": item.definition or "",
        "topic": next(iter(tags), None),
        "level": _level_value(item.difficulty_level),
        "skill": "vocabulary",
        "tags": tags,
        "concept_ids": [_vocab_concept_id(item.word)],
        "payload": {"pronunciation": item.pronunciation, "is_due": due},
    }


def _video_candidates() -> list[dict[str, Any]]:
    # ponytail: curated channels only. YouTube search results are not stored,
    # so a per-video candidate would burn API quota on every request; wire real
    # videos in once they are cached in api_cache_entries.
    return [
        {
            "item_id": channel["id"],
            "item_type": "video",
            "title": channel["name"],
            "description": channel.get("description", ""),
            "topic": channel.get("category"),
            "level": str(channel.get("level", "")).split("-")[0] or None,
            "skill": "listening",
            "tags": [channel.get("category", "")],
            "concept_ids": [],
            "payload": {"channel_id": channel["id"]},
        }
        for channel in CURATED_CHANNELS
    ]


def _as_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(tag).strip().lower() for tag in raw if str(tag).strip()]
    return []


def _first_tag(raw: Any) -> str | None:
    tags = _as_tags(raw)
    return tags[0] if tags else None


def _level_value(level: Any) -> str | None:
    return getattr(level, "value", level)
