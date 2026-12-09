"""Pure evidence helpers: hash, provenance, edit merge, override rules."""
import pytest

from app.models.course import Lesson
from app.services import content_evidence as ce


def mc(exercise_id: str, answer: str = "a") -> dict:
    return {
        "id": exercise_id,
        "ui_type": "multiple_choice",
        "type": "multiple_choice",
        "question": f"Question {exercise_id}?",
        "options": ["a", "b", "c"],
        "correct_answer": answer,
    }


def test_exercises_hash_ignores_key_order_and_changes_with_content():
    first = [{"id": "1", "question": "q", "options": ["a", "b"]}]
    reordered = [{"options": ["a", "b"], "question": "q", "id": "1"}]
    assert ce.exercises_hash(first) == ce.exercises_hash(reordered)
    assert ce.exercises_hash(first) != ce.exercises_hash([{**first[0], "question": "q2"}])
    assert len(ce.exercises_hash([])) == 64


def test_build_provenance_rejects_unknown_origin_and_stamps_ai_time():
    with pytest.raises(ValueError):
        ce.build_provenance("magic")
    assert ce.build_provenance("ai_agent")["generated_at"]
    assert ce.build_provenance("human")["generated_at"] is None


def test_verification_from_stats_maps_status_and_exercises():
    exercises = [mc("1"), {"id": "2", "ui_type": "short_writing_answer", "question": "q", "correct_answer": "x"}]
    stats = {
        "method": "blind-answer-v1", "status": "verified", "checked": 1, "agreed": 1, "dropped": ["9"],
        "exercises": {"1": "verified"},
    }
    verification = ce.verification_from_stats(stats, exercises)
    assert verification["status"] == "verified"
    assert verification["exercises"] == {"1": "verified", "2": "unverifiable", "9": "dropped"}
    unnamed = ce.verification_from_stats({"status": "verified", "method": "m"}, exercises)
    assert unnamed["exercises"] == {"1": "unverifiable", "2": "unverifiable"}
    refused = ce.verification_from_stats({"status": "unverified", "exercises": {"1": "verified"}}, exercises)
    assert refused["exercises"]["1"] == "unverifiable"
    assert ce.verification_from_stats({"status": "unverified"}, exercises)["status"] == "unavailable"
    assert ce.verification_from_stats(None, exercises)["status"] == "none"


def test_effective_provenance_falls_back_to_legacy_keys():
    batch = ce.effective_provenance(
        {"exercises": [mc("1")], "generated_by": "exercise-generation", "model": "m", "verification": {"status": "verified"}}
    )
    assert batch["origin"] == "ai_batch" and batch["model"] == "m" and batch["legacy_derived"] is True
    assert batch["verification"]["exercises"] == {"1": "unverifiable"}

    agent = ce.effective_provenance(
        {"exercises": [mc("1")], "generated_by": "cefr-content-agent", "generation_mode": "template", "source_job_id": "j"}
    )
    assert agent["origin"] == "ai_agent" and agent["generator"] == "deterministic" and agent["source_job_id"] == "j"

    assert ce.effective_provenance({"exercises": [mc("1")]})["origin"] == "legacy"
    assert ce.effective_provenance({"exercises": []})["origin"] == "human"
    assert ce.effective_provenance(None)["origin"] == "human"
    assert ce.is_ai_origin({"exercises": [mc("1")], "generated_by": "exercise-generation"})
    assert not ce.is_ai_origin({"exercises": [mc("1")]})


def test_merge_on_edit_ignores_client_provenance_and_keeps_stored_one():
    stored = ce.build_provenance(
        "ai_admin_draft",
        generator="exercise-generation",
        model="m",
        prompt_version="p1",
        verification={"method": "blind-answer-v1", "status": "verified", "exercises": {"1": "verified", "2": "verified"}},
    )
    old = {"exercises": [mc("1"), mc("2")], "provenance": stored}
    forged = ce.build_provenance("human", verification={"status": "verified", "exercises": {"1": "verified"}})
    new = {"exercises": [mc("1"), mc("2", "b")], "provenance": forged, "verification": {"status": "verified"}}

    merged = ce.merge_on_edit(old, new)

    assert merged["provenance"]["origin"] == "ai_admin_draft"
    assert merged["provenance"]["model"] == "m"
    assert merged["provenance"]["verification"]["exercises"] == {"1": "verified", "2": "edited"}
    assert merged["provenance"]["human_edited"] is True
    assert "verification" not in merged
    assert stored["verification"]["exercises"]["2"] == "verified"


def test_merge_on_edit_unchanged_exercises_stay_verified_and_untyped_client_copy_is_not_an_edit():
    stored = ce.build_provenance(
        "ai_batch", generator="g", model="m", prompt_version="p",
        verification={"status": "verified", "exercises": {"1": "verified"}},
    )
    old = {"exercises": [mc("1")], "provenance": stored}
    client_copy = {k: v for k, v in mc("1").items() if k != "type"}
    merged = ce.merge_on_edit(old, {"exercises": [client_copy]})
    assert merged["provenance"]["verification"]["exercises"] == {"1": "verified"}
    assert merged["provenance"]["human_edited"] is False


def test_merge_on_edit_removed_exercise_leaves_the_map_and_marks_human_edit():
    old = {"exercises": [mc("1"), mc("2")], "generated_by": "exercise-generation", "model": "m",
           "verification": {"status": "verified"}}
    merged = ce.merge_on_edit(old, {"exercises": [mc("1")]})
    assert merged["provenance"]["verification"]["exercises"] == {"1": "unverifiable"}
    assert merged["provenance"]["human_edited"] is True
    assert merged["generated_by"] == "exercise-generation"


def test_stamp_new_content_drops_client_evidence():
    stamped = ce.stamp_new_content({"exercises": [mc("1")], "provenance": {"origin": "ai_agent"}, "model": "x"})
    assert stamped["provenance"]["origin"] == "human"
    assert "model" not in stamped
    assert ce.stamp_new_content(None) is None


def test_clean_overrides_requires_reason_and_known_check():
    valid, problems = ce.clean_overrides({"level_fit": "  Intentional stretch vocabulary for this course.  "})
    assert valid == {"level_fit": "Intentional stretch vocabulary for this course."} and not problems
    valid, problems = ce.clean_overrides({"level_fit": "too short"})
    assert not valid and "at least 20" in problems[0]
    valid, problems = ce.clean_overrides({"review": "I reviewed everything personally, honest."})
    assert not valid and "cannot be overridden" in problems[0]


def test_unmet_applies_overrides_only_to_overridable_items():
    report = {
        "blockers": [{"check": "review", "message": "m"}],
        "overridable": [{"check": "level_fit", "message": "n"}],
    }
    assert [i["check"] for i in ce.unmet(report)] == ["review", "level_fit"]
    assert [i["check"] for i in ce.unmet(report, {"level_fit": "x" * 20})] == ["review"]


def approved_lesson(exercises: list) -> Lesson:
    lesson = Lesson(title="t", order_index=0, content={"exercises": exercises})
    lesson.review_status = "approved"
    lesson.reviewed_content_hash = ce.content_hash(lesson.content)
    return lesson


def test_assigning_changed_exercises_resets_approval_but_same_exercises_do_not():
    lesson = approved_lesson([mc("1")])
    lesson.content = {"exercises": [mc("1")], "provenance": {"origin": "human"}}
    assert lesson.review_status == "approved"
    lesson.content = {"exercises": [mc("1")], "extra": 1}
    assert lesson.review_status == "needs_review"
    lesson.review_status = "approved"
    lesson.content = {"exercises": [mc("1", "b")]}
    assert lesson.review_status == "needs_review"
    assert lesson.reviewed_content_hash is None and lesson.reviewed_by is None


def test_legacy_mark_is_cleared_by_an_exercise_change():
    lesson = Lesson(title="t", order_index=0, content={"exercises": [mc("1")]})
    lesson.review_status = "legacy"
    lesson.content = {"exercises": [mc("1"), mc("2")]}
    assert lesson.review_status == "needs_review"


def test_draft_content_marks_matched_exercises_from_the_draft_and_the_rest_edited():
    draft = ce.build_provenance(
        "ai_admin_draft", generator="g", model="m", prompt_version="p",
        verification={"status": "verified", "exercises": {"1": "verified", "2": "verified"}},
    )
    hashes = [ce.exercise_hash(mc("1")), ce.exercise_hash(mc("2"))]
    drafts = [(draft, hashes)]
    whole, matched = ce.merge_evidence({"exercises": []}, {"exercises": [mc("1"), mc("2")]}, drafts)
    assert matched == 2 and whole["provenance"]["human_edited"] is False
    partial, matched = ce.merge_evidence({"exercises": []}, {"exercises": [mc("1"), mc("3")]}, drafts)
    assert matched == 1
    assert partial["provenance"]["verification"]["exercises"] == {"1": "verified", "3": "edited"}
    assert partial["provenance"]["origin"] == "ai_admin_draft" and partial["provenance"]["human_edited"] is True
    _, matched = ce.merge_evidence({"exercises": []}, {"exercises": [mc("9")]}, drafts)
    assert matched == 0


def test_editor_normalised_options_are_not_an_edit():
    stored = {"exercises": [mc("1")], "provenance": ce.build_provenance(
        "ai_batch", generator="g", model="m", prompt_version="p",
        verification={"status": "verified", "exercises": {"1": "verified"}},
    )}
    normalised = mc("1")
    normalised["options"] = [
        {"id": "opt_x", "text": o, "is_correct": o == normalised["correct_answer"]} for o in normalised["options"]
    ]
    merged = ce.merge_on_edit(stored, {"exercises": [normalised]})
    assert merged["provenance"]["verification"]["exercises"] == {"1": "verified"}
    assert merged["provenance"]["human_edited"] is False
    again = {"exercises": merged["exercises"]}
    for o in again["exercises"][0]["options"]:
        o["id"] = "fresh-" + o["text"]
    assert ce.merge_on_edit(merged, again)["provenance"]["verification"]["exercises"] == {"1": "verified"}


def test_unmatched_exercises_keep_their_previous_marks_and_the_job_id():
    old_prov = ce.build_provenance(
        "ai_agent", generator="llm", model="m", prompt_version="p", source_job_id="job-1",
        verification={"status": "verified", "exercises": {"1": "verified"}},
    )
    old = {"exercises": [mc("1")], "provenance": old_prov}
    draft = ce.build_provenance(
        "ai_admin_draft", generator="g", model="m2", prompt_version="p2",
        verification={"status": "verified", "exercises": {"2": "verified"}},
    )
    merged, matched = ce.merge_evidence(old, {"exercises": [mc("1"), mc("2")]}, [(draft, [ce.exercise_hash(mc("2"))])])
    assert matched == 1
    provenance = merged["provenance"]
    assert provenance["source_job_id"] == "job-1" and provenance["origin"] == "ai_agent"
    assert provenance["verification"]["exercises"] == {"1": "verified", "2": "verified"}


def test_one_definition_of_a_verifiable_choice_for_producer_and_gate():
    from app.services.exercise_generation import is_verifiable

    dict_options = {**mc("1"), "options": [{"text": "a"}, {"text": "b"}]}
    assert is_verifiable(dict_options) and ce._is_choice(dict_options)
    assert not is_verifiable({"id": "x"}) and not ce._is_choice({"id": "x"})


def test_retyped_marks_survive_and_count_only_once_approved():
    stats = {"status": "verified", "method": "m", "exercises": {"1": "verified", "2": "retyped"}}
    assert ce.verification_from_stats(stats, [mc("1"), mc("2")])["exercises"] == {"1": "verified", "2": "retyped"}


def test_flags_follow_unchanged_exercises_and_are_dropped_on_edit():
    stats = {
        "status": "verified",
        "exercises": {"1": "verified", "2": "verified", "3": "dropped"},
        "flags": {"1": ["too hard"], "2": ["off topic"], "3": ["gone"]},
    }
    verification = ce.verification_from_stats(stats, [mc("1"), mc("2")])
    assert verification["flags"] == {"1": ["too hard"], "2": ["off topic"]}

    old = {"exercises": [mc("1"), mc("2")], "provenance": ce.build_provenance("ai_batch", verification=verification)}
    assert ce.unacknowledged_flags(old, ["1"]) == ["2"]

    merged = ce.merge_on_edit(old, {"exercises": [mc("1"), mc("2", "b")]})
    assert merged["provenance"]["verification"]["flags"] == {"1": ["too hard"]}
    assert "flags" not in ce.merge_on_edit(old, {"exercises": [mc("2", "b")]})["provenance"]["verification"]


@pytest.mark.asyncio
async def test_item_quality_issues_passes_lesson_vocab_targets_to_lint(monkeypatch):
    import uuid
    from types import SimpleNamespace

    captured = []

    async def fake_lint(level, exercises):
        captured.append((level, exercises))
        return [{"blocking": [], "warnings": []} for _ in exercises]

    monkeypatch.setattr(ce, "gate_item_lint", fake_lint)
    lesson = SimpleNamespace(
        id=uuid.uuid4(),
        title="Technical Debt",
        content={
            "exercises": [{**mc("1"), "concept_id": "vocab:technical_debt"}],
            "provenance": ce.build_provenance("ai_agent"),
        },
    )
    course = SimpleNamespace(level="B1")

    issues = await ce._item_quality_issues(course, [lesson], db=None)

    assert issues == []
    assert len(captured) == 1
    assert captured[0][0] == "B1"
    assert captured[0][1][0]["targets"] == ["technical debt"]


def test_concept_coverage_in_a_report_is_not_an_unmet_item():
    report = {"blockers": [], "overridable": [], "concept_coverage": {"coverage_pct": 0.0}}
    assert ce.unmet(report) == []
