"""Recommendation route behavior. Feature-derived signals (topic_affinity,
vocabulary_weakness, difficulty_preference) are covered in
test_feature_processor.py."""

import json

import pytest

from app.core.redis import RedisClient
from app.models.course import Course, Lesson, Unit
from app.models.learner_state import LearnerConceptState
from app.models.progress import LessonCompletion, UserCourseProgress
from app.services.feature_processor import INSIGHTS_CACHE_PREFIX
from app.services.recommendation_service import (
    _lesson_candidates,
    attach_mastery,
    build_profile,
)

pytestmark = pytest.mark.asyncio


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def get(self, key):
        return self.store.get(key)

    async def setex(self, key, ttl, value):
        self.store[key] = value


async def test_build_profile_uses_cached_insights_without_recomputing(
    db_session, test_user, monkeypatch
):
    """A cache hit from the Event Worker must short-circuit compute_insights
    entirely — proven with a marker value no recompute could ever produce."""
    fake = _FakeRedis()
    marker = {
        "topic_affinity": {"__from_cache__": 1.0},
        "vocabulary_weakness": {},
        "difficulty_preference": 0.0,
    }
    fake.store[f"{INSIGHTS_CACHE_PREFIX}{test_user.id}"] = json.dumps(marker)

    async def fake_get_instance():
        return fake

    monkeypatch.setattr(RedisClient, "get_instance", fake_get_instance)

    async def _boom(*_args, **_kwargs):
        raise AssertionError("compute_insights must not run on a cache hit")

    import app.services.recommendation_service as recommendation_service

    monkeypatch.setattr(recommendation_service, "compute_insights", _boom)

    profile = await build_profile(db_session, test_user.id)

    assert profile["topic_affinity"] == {"__from_cache__": 1.0}


async def test_build_profile_writes_through_on_cache_miss(
    db_session, test_user, monkeypatch
):
    fake = _FakeRedis()

    async def fake_get_instance():
        return fake

    monkeypatch.setattr(RedisClient, "get_instance", fake_get_instance)

    profile = await build_profile(db_session, test_user.id)

    assert profile["topic_affinity"] == {}
    cached = json.loads(fake.store[f"{INSIGHTS_CACHE_PREFIX}{test_user.id}"])
    assert cached["topic_affinity"] == {}


async def test_attach_mastery_loads_only_concepts_the_candidates_reference(
    db_session, test_user
):
    """LearnerConceptState is never pruned, so a long-running learner has
    thousands of rows. Only the ones the ranker will actually look up may be
    loaded and shipped."""
    for index in range(5):
        db_session.add(
            LearnerConceptState(
                user_id=test_user.id,
                concept_id=f"vocab:word{index}",
                mastery_probability=0.1 * index,
            )
        )
    await db_session.flush()

    candidates = [
        {"item_id": "a", "concept_ids": ["vocab:word1"]},
        {"item_id": "b", "concept_ids": ["vocab:word3"]},
    ]
    profile = await attach_mastery(db_session, test_user.id, {"mastery": {}}, candidates)

    assert set(profile["mastery"]) == {"vocab:word1", "vocab:word3"}


async def test_attach_mastery_is_a_noop_without_concept_labels(db_session, test_user):
    db_session.add(
        LearnerConceptState(
            user_id=test_user.id, concept_id="vocab:x", mastery_probability=0.9
        )
    )
    await db_session.flush()

    candidates = [{"item_id": "a", "concept_ids": []}]
    profile = await attach_mastery(db_session, test_user.id, {"mastery": {}}, candidates)

    assert profile["mastery"] == {}


async def test_endpoint_degrades_instead_of_failing(
    async_client, auth_headers: dict, monkeypatch
):
    """ai-service being unreachable must not take Home's rail down with it."""
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)

    response = await async_client.get(
        "/api/v1/recommendations?surface=home&limit=5", headers=auth_headers
    )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["degraded"] is True
    assert body["surface"] == "home"
    assert isinstance(body["items"], list)


async def test_lesson_candidates_come_only_from_published_enrolled_courses(
    db_session, test_user
):
    """Publish state lives on Course; Lesson has no is_published column."""
    titles = {}
    for published in (True, False):
        course = Course(
            title=f"c-{published}", language="en", level="A1", is_published=published
        )
        db_session.add(course)
        await db_session.flush()
        unit = Unit(course_id=course.id, title="u", order_index=0)
        db_session.add(unit)
        await db_session.flush()
        lesson = Lesson(
            course_id=course.id,
            unit_id=unit.id,
            title=f"l-{published}",
            order_index=0,
            content={"exercises": [{"id": "e1", "type": "multiple_choice"}]},
        )
        db_session.add(lesson)
        db_session.add(UserCourseProgress(user_id=test_user.id, course_id=course.id))
        titles[published] = lesson.title
    await db_session.flush()

    candidates = await _lesson_candidates(db_session, test_user.id)

    assert [c["title"] for c in candidates] == [titles[True]]


async def _course_with_units(db_session, user, unit_sizes: list[int]):
    course = Course(title="seq", language="en", level="A1", is_published=True)
    db_session.add(course)
    await db_session.flush()
    lessons = []
    for u_index, size in enumerate(unit_sizes):
        unit = Unit(course_id=course.id, title=f"u{u_index}", order_index=u_index)
        db_session.add(unit)
        await db_session.flush()
        for l_index in range(size):
            lesson = Lesson(
                course_id=course.id,
                unit_id=unit.id,
                title=f"u{u_index}l{l_index}",
                order_index=l_index,
                content={"exercises": [{"id": "e1", "type": "multiple_choice"}]},
            )
            db_session.add(lesson)
            lessons.append(lesson)
    db_session.add(UserCourseProgress(user_id=user.id, course_id=course.id))
    await db_session.flush()
    return lessons


async def test_lesson_candidates_exclude_locked_lessons(db_session, test_user):
    await _course_with_units(db_session, test_user, [2, 2])

    candidates = await _lesson_candidates(db_session, test_user.id)

    assert [c["title"] for c in candidates] == ["u0l0"]


async def test_lesson_candidates_advance_across_units_after_passing(
    db_session, test_user
):
    lessons = await _course_with_units(db_session, test_user, [1, 2])
    db_session.add(
        LessonCompletion(
            user_id=test_user.id,
            lesson_id=lessons[0].id,
            is_passed=True,
            best_score=100,
        )
    )
    await db_session.flush()

    candidates = await _lesson_candidates(db_session, test_user.id)

    assert [c["title"] for c in candidates] == ["u1l0"]


def test_lesson_candidates_carry_the_concepts_their_exercises_test():
    from types import SimpleNamespace

    from app.services.recommendation_service import MAX_LESSON_CONCEPTS, lesson_concept_ids

    lesson = SimpleNamespace(
        content={
            "exercises": [
                {"concept_id": "concept:grammar.past_simple"},
                {"concept_id": "grammar:past_simple"},
                {"concept_id": "vocab:hotel"},
                {"concept_id": None},
                {"question": "no concept"},
                "not a dict",
            ]
        }
    )
    assert lesson_concept_ids(lesson) == ["grammar:past_simple", "vocab:hotel"]
    assert lesson_concept_ids(SimpleNamespace(content=None)) == []
    many = SimpleNamespace(content={"exercises": [{"concept_id": f"vocab:w{i}"} for i in range(40)]})
    assert len(lesson_concept_ids(many)) == MAX_LESSON_CONCEPTS


async def test_weak_skills_never_name_speaking_or_writing(db_session, test_user, monkeypatch):
    from app.models.proficiency import SkillType as ModelSkillType
    from app.models.proficiency import UserProficiencyProfile, UserSkillScore

    profile = UserProficiencyProfile(user_id=test_user.id, assessed_level="A2")
    db_session.add(profile)
    await db_session.flush()
    for skill, score in (
        (ModelSkillType.SPEAKING, 1.0),
        (ModelSkillType.WRITING, 2.0),
        (ModelSkillType.GRAMMAR, 50.0),
        (ModelSkillType.READING, 60.0),
    ):
        db_session.add(UserSkillScore(profile_id=profile.id, skill=skill, score=score, exercises_completed=1))
    await db_session.commit()

    async def fake_get_instance():
        return _FakeRedis()

    monkeypatch.setattr(RedisClient, "get_instance", fake_get_instance)

    result = await build_profile(db_session, test_user.id)

    assert result["weak_skills"] == ["grammar", "reading"]
