"""One test per blocking validation gate in content_agent_validation."""

from __future__ import annotations

import copy

from app.services.content_agent_validation import (
    drop_unplayable_exercises,
    gate_error_lines,
    validate_artifact,
)


def _base_artifact() -> dict:
    """Minimal valid artifact that passes all gates."""
    return {
        "schema_version": 2,
        "prompt_version": "cefr-course-v2",
        "generation_key": "a" * 64,
        "source_manifest": [
            {
                "snapshot_id": f"cefr_j:1.0:{'b' * 64}",
                "source_name": "cefr_j",
                "source_version": "1.0",
                "official_url": "https://github.com/openlanguageprofiles/olp-en-cefrj",
                "license_id": "LicenseRef-CEFR-J-Commercial",
                "license_url": "https://lexilingo.me/licenses/cefr-j",
                "attribution_text": "CEFR-J licensed dataset",
                "retrieved_at": "2026-06-15T00:00:00Z",
                "raw_checksum": "b" * 64,
                "normalized_sha256": "c" * 64,
                "normalized_bytes": 128,
                "record_checksum_root": "d" * 64,
                "adapter_version": 1,
                "record_count": 1,
            }
        ],
        "courses": [
            {
                "title": "Test Course A1",
                "language": "en",
                "level": "A1",
                "tags": [],
                "units": [
                    {
                        "title": "Unit 1",
                        "order_index": 0,
                        "lessons": [
                            {
                                "title": "Lesson 1",
                                "order_index": 0,
                                "estimated_minutes": 10,
                                "xp_reward": 20,
                                "vocabulary": [
                                    {
                                        "word": "hello",
                                        "definition": "A common greeting used to begin a conversation.",
                                        "part_of_speech": "interjection",
                                        "difficulty_level": "A1",
                                        "license_mode": "generated",
                                        "source_name": "generated",
                                        "topic": "greetings",
                                    }
                                ],
                                "exercises": [
                                    {
                                        "id": "ex-001",
                                        "type": "multiple_choice",
                                        "ui_type": "multiple_choice",
                                        "question": "What does 'hello' mean?",
                                        "options": ["A greeting", "Goodbye", "Thank you"],
                                        "correct_answer": "A greeting",
                                        "difficulty": 1,
                                        "points": 10,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "quality": {"blocking_errors": [], "warnings": [], "metrics": {}},
    }


def _pins(artifact: dict) -> list[dict]:
    return [dict(artifact["source_manifest"][0])]


def test_valid_artifact_passes_all_gates() -> None:
    artifact = _base_artifact()
    report = validate_artifact(artifact, pinned_snapshots=_pins(artifact))
    assert not report.is_blocking
    assert report.metrics["course_count"] == 1
    assert report.metrics["lesson_count"] == 1


# --- schema_version gate ---


def test_wrong_schema_version_is_blocking() -> None:
    art = _base_artifact()
    art["schema_version"] = 1
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "SCHEMA_VERSION" in codes


def test_missing_schema_version_is_blocking() -> None:
    art = _base_artifact()
    del art["schema_version"]
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "SCHEMA_VERSION" in codes


# --- manifest_coverage gate ---


def test_empty_manifest_is_blocking() -> None:
    art = _base_artifact()
    art["source_manifest"] = []
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "MANIFEST_EMPTY" in codes


def test_manifest_non_object_entry_is_blocking() -> None:
    art = _base_artifact()
    art["source_manifest"] = ["not-an-object"]
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "MANIFEST_ENTRY_TYPE" in codes


def test_manifest_missing_integrity_fields_is_blocking() -> None:
    art = _base_artifact()
    del art["source_manifest"][0]["raw_checksum"]
    report = validate_artifact(art)
    assert "MANIFEST_FIELDS_MISSING" in {
        error.code for error in report.blocking_errors
    }


def test_pinned_snapshot_mismatch_is_blocking() -> None:
    art = _base_artifact()
    pin = dict(art["source_manifest"][0])
    pin["raw_checksum"] = "c" * 64
    report = validate_artifact(art, pinned_snapshots=[pin])
    assert "PINNED_SNAPSHOT_MISMATCH" in {
        error.code for error in report.blocking_errors
    }


# --- course level gate ---


def test_invalid_course_level_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["level"] = "Z9"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_COURSE_LEVEL" in codes


def test_courses_must_be_a_list_without_crashing() -> None:
    art = _base_artifact()
    art["courses"] = "not-a-list"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "COURSES_TYPE" in codes
    assert report.metrics["course_count"] == 0


def test_course_and_child_entries_must_be_objects_without_crashing() -> None:
    art = _base_artifact()
    art["courses"] = [
        "not-a-course",
        {
            "title": "Broken course",
            "level": "A1",
            "units": [
                "not-a-unit",
                {
                    "title": "Broken unit",
                    "order_index": 0,
                    "lessons": [
                        "not-a-lesson",
                        {
                            "title": "Broken lesson",
                            "order_index": 0,
                            "vocabulary": ["not-vocabulary"],
                            "exercises": ["not-exercise"],
                        },
                    ],
                },
            ],
        },
    ]
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert {
        "COURSE_ENTRY_TYPE",
        "UNIT_ENTRY_TYPE",
        "LESSON_ENTRY_TYPE",
        "VOCABULARY_ENTRY_TYPE",
        "EXERCISE_ENTRY_TYPE",
    }.issubset(codes)


def test_empty_units_and_lessons_are_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"] = []
    report = validate_artifact(art)
    assert "NO_UNITS" in {error.code for error in report.blocking_errors}

    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"] = []
    report = validate_artifact(art)
    assert "NO_LESSONS" in {error.code for error in report.blocking_errors}


# --- license gate ---


def test_unstorable_license_mode_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["license_mode"] = "scraped"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_LICENSE_MODE" in codes


def test_generated_vocab_cannot_claim_imported_license_mode() -> None:
    art = _base_artifact()
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab["license_mode"] = "approved_dataset"
    report = validate_artifact(art, pinned_snapshots=_pins(art))
    assert "GENERATED_LICENSE_MODE_INVALID" in {
        error.code for error in report.blocking_errors
    }


def test_admin_upload_manifest_must_match_attested_upload() -> None:
    art = _base_artifact()
    manifest = {
        "snapshot_id": f"admin_upload:job:test:{'d' * 64}",
        "source_name": "admin_upload",
        "source_version": "job-upload-v1",
        "official_url": "https://lexilingo.me/admin/content-agent/uploads",
        "license_id": "LicenseRef-Admin-Owned",
        "license_url": "https://lexilingo.me/legal/content-upload-rights",
        "attribution_text": "Administrator-owned or licensed upload",
        "retrieved_at": "2026-06-15T00:00:00Z",
        "raw_checksum": "b" * 64,
        "normalized_sha256": "c" * 64,
        "normalized_bytes": 128,
        "record_checksum_root": "d" * 64,
        "adapter_version": 1,
        "record_count": 1,
    }
    art["source_manifest"] = [manifest]
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab.update(
        {
            "source_name": "admin_upload",
            "license_mode": "admin_owned",
            "source_version": "job-upload-v1",
            "source_record_id": "admin_upload:1:hello",
            "license_id": "LicenseRef-Admin-Owned",
            "license_url": "https://lexilingo.me/legal/content-upload-rights",
            "attribution_text": "Administrator-owned or licensed upload",
            "raw_checksum": "b" * 64,
            "record_checksum": "1" * 64,
            "lineage": {
                "adapter": "admin_upload",
                "adapter_version": 1,
                "raw_path": "content-agent-upload/test",
            },
            "content_usage": "full_text",
        }
    )
    report = validate_artifact(
        art,
        admin_upload={"checksum": "e" * 64, "row_count": 1},
    )
    assert "ADMIN_UPLOAD_CHECKSUM_MISMATCH" in {
        error.code for error in report.blocking_errors
    }


# --- unique lesson orders gate ---


def test_duplicate_lesson_order_is_blocking() -> None:
    art = _base_artifact()
    lesson = art["courses"][0]["units"][0]["lessons"][0]
    second = copy.deepcopy(lesson)
    second["title"] = "Lesson 2 (duplicate order)"
    art["courses"][0]["units"][0]["lessons"].append(second)
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "DUPLICATE_LESSON_ORDER" in codes


# --- definition length gate ---


def test_definition_too_short_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["definition"] = "short"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "DEFINITION_TOO_SHORT" in codes


def test_definition_empty_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["definition"] = ""
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "DEFINITION_TOO_SHORT" in codes


# --- POS enum gate ---


def test_invalid_pos_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["part_of_speech"] = "gerund"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_POS" in codes


# --- CEFR enum gate ---


def test_invalid_vocab_cefr_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["difficulty_level"] = "X1"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_VOCAB_CEFR" in codes


# --- URL gate ---


def test_invalid_source_url_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["source_url"] = "not-a-url"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_SOURCE_URL" in codes


def test_valid_source_url_passes() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["source_url"] = (
        "https://example.com/word"
    )
    report = validate_artifact(art)
    assert "INVALID_SOURCE_URL" not in {e.code for e in report.blocking_errors}


# --- exercise id gate ---


def test_missing_exercise_id_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]["id"] = ""
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "EXERCISE_MISSING_ID" in codes


def test_duplicate_exercise_id_is_blocking() -> None:
    art = _base_artifact()
    lesson = art["courses"][0]["units"][0]["lessons"][0]
    second_ex = copy.deepcopy(lesson["exercises"][0])
    second_ex["question"] = "A different question?"
    lesson["exercises"].append(second_ex)
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "DUPLICATE_EXERCISE_ID" in codes


# --- type/ui_type gate ---


def test_invalid_exercise_type_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]["type"] = "drag_drop"
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "INVALID_EXERCISE_TYPE" in codes


def test_missing_ui_type_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]["ui_type"] = ""
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "MISSING_UI_TYPE" in codes


def test_ui_type_must_match_base_exercise_type() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"][0][
        "ui_type"
    ] = "dictation"
    report = validate_artifact(art)
    assert "EXERCISE_UI_TYPE_MISMATCH" in {
        error.code for error in report.blocking_errors
    }


# --- options gate ---


def test_mc_with_only_one_option_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]["options"] = ["Only one"]
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "MC_INSUFFICIENT_OPTIONS" in codes


def test_ambiguous_exercise_is_blocking() -> None:
    art = _base_artifact()
    exercise = art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]
    exercise["options"] = ["A greeting", "a greeting.", "Goodbye"]
    report = validate_artifact(art)
    errors = [e for e in report.blocking_errors if e.code == "EXERCISE_SHAPE_INVALID"]
    assert errors and errors[0].path.endswith("exercises[0]")
    assert "ambiguous" in errors[0].message


def test_misused_writing_apply_would_repair_is_not_blocking() -> None:
    art = _base_artifact()
    exercise = art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]
    exercise.update(
        type="fill_blank",
        ui_type="short_writing_answer",
        question="The sky is blue.",
        options=["True", "False"],
        correct_answer="True",
    )
    report = validate_artifact(art)
    assert "EXERCISE_SHAPE_INVALID" not in {e.code for e in report.blocking_errors}


def _lesson(art: dict) -> dict:
    return art["courses"][0]["units"][0]["lessons"][0]


def test_template_lesson_warns_but_does_not_block() -> None:
    art = _base_artifact()
    _lesson(art)["generation_mode"] = "template"
    report = validate_artifact(art)
    assert [w.code for w in report.warnings if w.code.startswith("LESSON_")] == [
        "LESSON_TEMPLATE_FALLBACK"
    ]
    assert not [e for e in report.blocking_errors if e.code.startswith("LESSON_")]


def test_llm_lesson_without_verification_warns() -> None:
    art = _base_artifact()
    _lesson(art)["generation_mode"] = "llm"
    report = validate_artifact(art)
    assert "LESSON_UNVERIFIED" in {w.code for w in report.warnings}


def test_untagged_lesson_and_unchecked_verification_warn() -> None:
    art = _base_artifact()
    assert [w.code for w in validate_artifact(art).warnings if w.code.startswith("LESSON_")] == ["LESSON_NO_MODE"]
    _lesson(art).update(generation_mode="llm", verification={"method": "m", "checked": 0, "status": "none"})
    assert "LESSON_UNVERIFIED" in {w.code for w in validate_artifact(art).warnings}


def test_verified_llm_lesson_does_not_warn() -> None:
    art = _base_artifact()
    _lesson(art).update(
        generation_mode="llm",
        verification={"method": "blind-answer-v1", "checked": 3, "agreed": 3, "dropped": []},
    )
    assert not [w for w in validate_artifact(art).warnings if w.code.startswith("LESSON_")]


# --- audio question gate ---


def test_audio_exercise_without_question_is_blocking() -> None:
    art = _base_artifact()
    ex = art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]
    ex["audio_url"] = "https://cdn.example.com/audio.mp3"
    ex["question"] = ""
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "MISSING_AUDIO_QUESTION" in codes


# --- counts gate ---


def test_lesson_with_no_vocabulary_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"] = []
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "NO_VOCABULARY" in codes


def test_lesson_with_no_exercises_is_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"] = []
    report = validate_artifact(art)
    codes = {e.code for e in report.blocking_errors}
    assert "NO_EXERCISES" in codes


# --- translation shape (warning only) ---


def test_empty_translation_vi_is_warning_not_blocking() -> None:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["translation_vi"] = ""
    report = validate_artifact(art, pinned_snapshots=_pins(art))
    warn_codes = {w.code for w in report.warnings}
    assert "EMPTY_TRANSLATION_VI" in warn_codes
    assert not report.is_blocking


# --- metrics ---


def test_metrics_counts_are_accurate() -> None:
    art = _base_artifact()
    report = validate_artifact(art, pinned_snapshots=_pins(art))
    assert report.metrics["vocabulary_count"] == 1
    assert report.metrics["exercise_count"] == 1
    assert report.metrics["unit_count"] == 1


# --- enrichment lineage gate ---


def _enriched_artifact() -> tuple[dict, list[dict]]:
    art = _base_artifact()
    seed = art["source_manifest"][0]
    oewn = {
        **seed,
        "snapshot_id": f"oewn:2025:{'e' * 64}",
        "source_name": "oewn",
        "source_version": "2025",
        "license_id": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution_text": "Open English WordNet 2025",
        "raw_checksum": "e" * 64,
    }
    art["source_manifest"].append(oewn)
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab.update(
        {
            "definition": "a building for people to live in",
            "part_of_speech": "noun",
            "license_mode": "approved_dataset",
            "source_name": "cefr_j",
            "source_url": "https://github.com/openlanguageprofiles/olp-en-cefrj",
            "source_record_id": "row:2",
            "record_checksum": "f" * 64,
            "content_usage": "label_only",
            "source_version": seed["source_version"],
            "license_id": seed["license_id"],
            "license_url": seed["license_url"],
            "attribution_text": seed["attribution_text"],
            "raw_checksum": seed["raw_checksum"],
            "lineage": {
                "adapter": "cefr_j",
                "adapter_version": 1,
                "raw_path": "cefrj.csv",
                "enrichment": [
                    {
                        "source_name": "oewn",
                        "snapshot_id": oewn["snapshot_id"],
                        "fields": ["definition"],
                    }
                ],
            },
        }
    )
    return art, [dict(seed), dict(oewn)]


def test_enrichment_from_a_pinned_reference_snapshot_passes() -> None:
    art, pins = _enriched_artifact()
    report = validate_artifact(art, pinned_snapshots=pins)
    assert not report.is_blocking, [e.code for e in report.blocking_errors]


def test_enrichment_from_an_unpinned_source_is_blocking() -> None:
    art, pins = _enriched_artifact()
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab["lineage"]["enrichment"][0]["source_name"] = "wikidata"
    report = validate_artifact(art, pinned_snapshots=pins)
    assert "ENRICHMENT_SOURCE_NOT_PINNED" in {e.code for e in report.blocking_errors}


def test_enrichment_from_a_different_snapshot_is_blocking() -> None:
    art, pins = _enriched_artifact()
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab["lineage"]["enrichment"][0]["snapshot_id"] = f"oewn:2024:{'9' * 64}"
    report = validate_artifact(art, pinned_snapshots=pins)
    assert "ENRICHMENT_SNAPSHOT_MISMATCH" in {e.code for e in report.blocking_errors}


def test_malformed_enrichment_lineage_is_blocking_without_crashing() -> None:
    art, pins = _enriched_artifact()
    vocab = art["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    vocab["lineage"]["enrichment"] = "oewn"
    report = validate_artifact(art, pinned_snapshots=pins)
    assert "ENRICHMENT_INVALID" in {e.code for e in report.blocking_errors}


def test_a_shape_problem_names_the_exercise_and_the_reason() -> None:
    # Production: the key repeated inside its value. Apply answered only
    # "EXERCISE_SHAPE_INVALID" and the preview listed no blocking error at all.
    art = _base_artifact()
    exercise = art["courses"][0]["units"][0]["lessons"][0]["exercises"][0]
    exercise.update(
        type="matching",
        ui_type="match_word_to_meaning",
        options=["market", "bakery", "market: a place", "bakery: a shop"],
        correct_answer="market: a place, bakery: a shop",
    )

    lines = gate_error_lines(validate_artifact(art, pinned_snapshots=_pins(art)))

    assert any(
        line.startswith("EXERCISE_SHAPE_INVALID at courses[0].units[0].lessons[0].exercises[0]")
        and line.endswith(": correct_answer pairs do not match the options")
        for line in lines
    ), lines


def _lesson_with(exercises: list[dict]) -> dict:
    art = _base_artifact()
    art["courses"][0]["units"][0]["lessons"][0]["exercises"] = exercises
    return art


def _mc(n: int) -> dict:
    return {"id": f"e{n}", "type": "multiple_choice", "ui_type": "multiple_choice",
            "question": f"Q{n}?", "options": ["a", "b"], "correct_answer": "a"}


def test_unplayable_generated_exercises_are_dropped_before_the_gates_run() -> None:
    # Production preview: four model-written items, each wrong in its own way,
    # blocked the whole course at apply.
    no_options = {"id": "x1", "type": "multiple_choice", "ui_type": "reading_comprehension",
                  "question": "Did you wait because the bus was early?", "options": [], "correct_answer": "No"}
    bad_bank = {"id": "x2", "type": "reorder", "ui_type": "arrange_the_sentence", "question": "Order it.",
                "options": ["my", "I", "am", "carrying", "umbrella", "the", "my"],
                "correct_answer": "I am carrying my umbrella"}
    art = _lesson_with([_mc(1), no_options, _mc(2), bad_bank, _mc(3)])

    notes = drop_unplayable_exercises(art)

    kept = art["courses"][0]["units"][0]["lessons"][0]["exercises"]
    assert [e["id"] for e in kept] == ["e1", "e2", "e3"]
    assert len(notes) == 2
    assert notes[0].startswith("dropped courses[0].units[0].lessons[0].exercises[1] (reading_comprehension)")
    assert not validate_artifact(art, pinned_snapshots=_pins(art)).is_blocking


def test_a_lesson_that_would_keep_too_little_is_left_for_the_gate_to_block() -> None:
    broken = {"id": "x1", "type": "multiple_choice", "ui_type": "multiple_choice",
              "question": "Q?", "options": [], "correct_answer": "a"}
    art = _lesson_with([_mc(1), _mc(2), broken])

    assert drop_unplayable_exercises(art) == []
    assert len(art["courses"][0]["units"][0]["lessons"][0]["exercises"]) == 3
    assert validate_artifact(art, pinned_snapshots=_pins(art)).is_blocking


def test_a_drop_never_takes_a_lesson_s_last_production_task() -> None:
    gap_without_blank = {"id": "x1", "type": "fill_blank", "ui_type": "dialogue_completion",
                         "question": "Reply politely.", "options": [], "correct_answer": "Yes, please."}
    art = _lesson_with([_mc(1), _mc(2), _mc(3), gap_without_blank])

    assert drop_unplayable_exercises(art) == []
    assert validate_artifact(art, pinned_snapshots=_pins(art)).is_blocking


def test_dropping_an_unplayable_exercise_marks_it_dropped_in_the_verification_map() -> None:
    no_options = {"id": "x1", "type": "multiple_choice", "ui_type": "reading_comprehension",
                  "question": "Did you wait?", "options": [], "correct_answer": "No"}
    art = _lesson_with([_mc(1), no_options, _mc(2), _mc(3)])
    lesson = art["courses"][0]["units"][0]["lessons"][0]
    lesson["verification"] = {"method": "m", "status": "verified", "checked": 4, "exercises": {"e1": "verified"}}

    drop_unplayable_exercises(art)

    assert lesson["verification"]["exercises"]["x1"] == "dropped"
