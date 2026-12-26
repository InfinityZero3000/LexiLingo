import pytest

from api.services.learner_card import (
    course_suggestions,
    detect_learner_intents,
    render_card_facts,
)

CARD = {
    "display_name": "Thang",
    "native_language": "vi",
    "member_since": "2026-01-04",
    "goal": "career",
    "interest": "technology",
    "cefr_level": "B1",
    "assessed_level": "B2",
    "overall_score": 71.5,
    "total_xp": 4200,
    "numeric_level": 12,
    "rank": "gold",
    "streak_days": 9,
    "lessons_completed": 63,
    "exercises_completed": 812,
    "skills": {
        "speaking": {"score": 44.0, "level": "B1", "exercises": 20},
        "reading": {"score": 78.0, "level": "B2", "exercises": 90},
    },
    "enrolled_courses": [
        {"course_id": "c1", "title": "Business English", "level": "B2", "progress": 40.0}
    ],
    "suggested_courses": [
        {"course_id": "c2", "title": "IELTS Prep", "level": "B2", "description": "d"}
    ],
}


def test_only_relevant_turns_pull_the_card():
    assert detect_learner_intents("How do I use the present perfect?") == set()
    assert detect_learner_intents("Sửa giúp tôi câu này nhé") == set()
    assert "identity" in detect_learner_intents("tên tôi là gì?")
    assert "progress" in detect_learner_intents("trình độ của tôi hiện tại ra sao")
    assert "course" in detect_learner_intents("khóa học nào phù hợp với tôi?")
    assert "course" in detect_learner_intents("what should I learn next?")


def test_gate_catches_the_natural_phrasings_keyword_matching_first_missed():
    assert "course" in detect_learner_intents("Mình nên bắt đầu từ đâu?")
    assert "course" in detect_learner_intents("Khoá nào hợp với em bây giờ?")
    assert "progress" in detect_learner_intents("Mình học được bao nhiêu bài rồi?")
    assert "progress" in detect_learner_intents("Tôi đang học gì vậy?")
    assert "progress" in detect_learner_intents("Where should I start? no — how am I doing?")


def test_facts_render_only_the_slice_the_turn_asked_for():
    courses_only = render_card_facts(CARD, {"course"})
    assert "IELTS Prep" in courses_only
    assert "Business English" in courses_only
    # A course question must not drag the learner's XP and streak into the prompt.
    assert "streak" not in courses_only
    assert "4200" not in courses_only

    progress = render_card_facts(CARD, {"progress"})
    assert "B2" in progress and "4200" in progress and "streak 9 days" in progress
    # Weakest skill first, so the model leads with what needs work.
    assert progress.index("speaking 44.0") < progress.index("reading 78.0")


def test_no_facts_without_intent_or_card():
    assert render_card_facts(CARD, set()) == ""
    assert render_card_facts({}, {"progress"}) == ""


def test_invalid_cross_script_name_is_not_added_to_identity_facts():
    card = {**CARD, "display_name": "بالتأكيد", "native_language": "vi"}
    facts = render_card_facts(card, {"identity"})

    assert "Name:" not in facts
    assert "بالتأكيد" not in facts


def test_course_rows_are_attached_only_for_course_turns():
    assert course_suggestions(CARD, {"course"})[0]["course_id"] == "c2"
    assert course_suggestions(CARD, {"progress"}) == []


def test_a_chosen_level_above_the_certified_one_is_not_stated_as_a_result():
    card = {**CARD, "certified_level": "B1", "level_verified": False}
    progress = render_card_facts(card, {"progress"})
    assert "B2 (chosen by the learner, not yet confirmed by a test; certified level B1)" in progress


def test_a_verified_or_older_card_reads_as_before():
    verified = render_card_facts({**CARD, "certified_level": "B2", "level_verified": True}, {"progress"})
    older = render_card_facts(CARD, {"progress"})
    for text in (verified, older):
        assert "CEFR level: B2 (overall score 71.5/100)" in text
        assert "chosen by the learner" not in text


@pytest.mark.asyncio
async def test_backend_profile_reads_the_card_and_never_without_a_user(monkeypatch):
    from unittest.mock import AsyncMock

    import api.services.learner_card as lc

    fetch = AsyncMock(return_value=CARD)
    monkeypatch.setattr(lc, "get_learner_card", fetch)
    assert await lc.backend_profile("u1") == {"level": "B2", "goal": "career", "interest": "technology"}
    assert await lc.backend_profile(None) is None
    fetch.assert_awaited_once_with("u1")
    fetch.return_value = None
    assert await lc.backend_profile("u2") is None


@pytest.mark.asyncio
async def test_learner_card_url_escapes_the_user_id(monkeypatch):
    """A user id is one path segment: '../' or '?' must not reach another backend route."""
    from unittest.mock import AsyncMock

    import httpx

    import api.services.learner_card as lc

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode())
        return httpx.Response(200, json={"assessed_level": "B1"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(lc.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(lc, "_cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(lc, "_cache_set", AsyncMock())
    monkeypatch.setattr(lc.settings, "LEARNER_STATE_INTERNAL_TOKEN", "tok")
    monkeypatch.setattr(lc.settings, "LEARNER_STATE_API_URL", "http://backend/api/v1/internal")

    assert await lc.get_learner_card("../admin?x=1") == {"assessed_level": "B1"}
    assert seen == ["/api/v1/internal/learner-card/..%2Fadmin%3Fx%3D1"]
