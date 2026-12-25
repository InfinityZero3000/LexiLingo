"""The pure rules behind AI-drafted exam questions."""

import random

import pytest

from app.services import question_bank_builder as b


def _draft(**over) -> b.Draft:
    values = dict(
        level="C2", kind="grammar", focus="inversion",
        prompt="Had the committee ___ the consequences, it would have acted sooner.",
        options=["foreseen", "foresee", "foreseeing", "to foresee"], answer="foreseen",
        explanation="Inverted third conditional takes the past participle.",
    )
    values.update(over)
    return b.Draft(**values)


def test_the_split_is_40_40_20_and_keeps_every_draft():
    assert b.split_blueprint(80) == {"grammar": 32, "vocabulary": 32, "cloze": 16}
    for count in (1, 7, 55, 80, 101):
        assert sum(b.split_blueprint(count).values()) == count


def test_every_level_has_focus_areas_for_every_kind():
    assert set(b.DESCRIPTORS) == set(b.LEVELS) == {"A2", "B1", "B2", "C1", "C2"}
    for level in b.LEVELS:
        assert set(b.DESCRIPTORS[level]) == set(b.BLUEPRINT)
        assert all(len(focuses) >= 3 for focuses in b.DESCRIPTORS[level].values())


def test_the_c2_descriptors_cover_the_companion_volume_themes():
    text = " ".join(f for kinds in b.DESCRIPTORS["C2"].values() for f in kinds).lower()
    for theme in ("range", "register", "connotation", "hedging", "cohesive", "inversion", "fronting"):
        assert theme in text, theme


def test_batches_rotate_through_the_focus_areas():
    batches = b.plan_batches("C2", 80, batch_size=8)
    assert sum(x.size for x in batches) == 80
    assert all(1 <= x.size <= 8 for x in batches)
    grammar = [x.focus for x in batches if x.kind == "grammar"]
    assert len(set(grammar)) == min(len(grammar), len(b.DESCRIPTORS["C2"]["grammar"]))
    with pytest.raises(ValueError):
        b.plan_batches("A1", 8)


def test_the_prompt_is_versioned_and_asks_for_one_gap_and_one_answer():
    system, user = b.generation_prompt(b.Batch("C1", "cloze", "an academic abstract", 8))
    assert b.PROMPT_VERSION == "qbank-gen-v1"
    assert "CEFR level C1" in user and "at most 60 words" in user and "exactly one gap" in user
    assert "Never reproduce" in system


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({}, None),
        ({"prompt": "Had the committee ___ it, it would have ___ sooner."}, "exactly one gap"),
        ({"prompt": "Had the committee foreseen it, it would have acted sooner."}, "exactly one gap"),
        ({"options": ["foreseen", "foresee", "foreseeing"]}, "exactly 4 options"),
        ({"options": ["foreseen", "Foreseen", "foreseeing", "to foresee"]}, "repeat"),
        ({"answer": "foreseeen"}, "exactly one of the options"),
        ({"answer": "Foreseen"}, "exactly one of the options"),
        ({"explanation": ""}, "explanation"),
        ({"kind": "cloze", "prompt": " ".join(["word"] * 61) + " ___ end."}, "longer than 60"),
        ({"options": ["foreseen", "foresee", "___", "to foresee"]}, "gap or too long"),
    ],
)
def test_shape_checks(change, fragment):
    problems = b.shape_problems(_draft(**change))
    if fragment is None:
        assert problems == []
    else:
        assert any(fragment in p for p in problems), problems


# Each case is a real prod draft from the first review round (2026-12-25).
@pytest.mark.parametrize(
    ("prompt", "options", "answer", "fragment"),
    [
        ("___ the committee reviewed the data, the advice would have been sounder.",
         ["Should the committee", "Had the committee", "Were the committee to", "Could the committee have"],
         "Had the committee", "repeats the words"),
        ("At no time ___ the patient left unattended.",
         ["the patient were", "were the patient", "the patient was", "was the patient"], "was the patient",
         "repeats the words"),
        ("She finally managed to ___ her landlord lower the rent.",
         ["get him to", "have him to", "make him to", "let him to"], "get him to", "pronoun"),
        ("Only by confronting the issue ___ the organisation to recover.",
         ["it was able", "was it able", "it is able", "able was it"], "was it able", "pronoun"),
        ("When the scandal broke, the CEO ___ the junior staff.",
         ["threw them under the wheel", "threw them under the cart", "threw them under the train",
          "threw them under the bus"], "threw them under the bus", "pronoun"),
        ("___ the considerable risk, the board voted to proceed.",
         ["Notwithstanding of", "Notwithstanding", "Notwithstanding to", "Notwithstanding from"],
         "Notwithstanding", "every distractor"),
        # Sound items from the same round stay.
        ("By the time we arrived, they were already ___; the first arrests came at noon.",
         ["in the thicket of it", "in the thick of it", "in the thick of that", "in the thick of them"],
         "in the thick of it", None),
        ("Unless you ___ your homework by Friday, the teacher will give you extra work.",
         ["finish", "will finish", "finished", "would finish"], "finish", None),
        ("Hardly ___ the gate when a gust of wind tore the banner down.",
         ["had we passed", "we had passed", "did we passed", "we passed"], "had we passed", None),
    ],
)
def test_cue_checks(prompt, options, answer, fragment):
    problems = b.cue_problems(_draft(prompt=prompt, options=options, answer=answer))
    if fragment is None:
        assert problems == []
    else:
        assert any(fragment in p for p in problems), problems


def test_a_cloze_of_exactly_sixty_words_is_allowed():
    passage = " ".join(["word"] * 59) + " ___"
    assert b.shape_problems(_draft(kind="cloze", prompt=passage)) == []


def test_raw_drafts_are_normalised_or_refused():
    batch = b.Batch("C2", "grammar", "x", 1)
    draft = b.draft_from_raw({"prompt": "Seldom {blank} it so.", "options": [" a "], "answer": " a ",
                              "explanation": "e", "concept_id": " ", "grammar_point": "Inversion"}, batch)
    assert draft.prompt == "Seldom ___ it so." and draft.options == ["a"] and draft.concept_id is None
    assert b.draft_from_raw({"prompt": 3}, batch) is None
    assert b.draft_from_raw({"prompt": "p ___", "options": ["a", 1], "answer": "a"}, batch) is None


def test_duplicates_are_exact_after_normalising_or_near_by_token_overlap():
    index = b.StemIndex(["Had the committee ___ the consequences, it would have acted sooner."])
    assert index.duplicate_of("had the committee ___ the CONSEQUENCES it would have acted sooner")
    assert index.duplicate_of("Had the committee ___ the consequences, it would have acted much sooner.")
    assert not index.duplicate_of("Not until the figures were published ___ the full scale of the problem.")
    index.add("Never ___ I seen such a thing before in my life.")
    assert index.duplicate_of("Never ___ I seen such a thing before in my life!")


def test_jaccard_threshold_is_the_plan_value():
    assert b.JACCARD_DUPLICATE == 0.8
    assert b.jaccard("a b c d", "a b c d") == 1.0
    assert b.jaccard("a b c d e", "a b c d f") == pytest.approx(4 / 6)


def test_shuffling_changes_the_order_when_it_can():
    rng = random.Random(3)
    options = ["a", "b", "c", "d"]
    again = b.shuffled(options, rng, differ_from=options)
    assert sorted(again) == sorted(options) and again != options and options == ["a", "b", "c", "d"]


def test_lint_exercise_reads_a_draft_and_a_row_the_same_way():
    from app.models.content import QuestionItem

    draft = _draft(kind="vocabulary")
    from_draft = b.lint_exercise(draft)
    assert from_draft["ui_type"] == "collocation_choice" and from_draft["question"].count("{blank}") == 1
    row = QuestionItem(prompt=draft.prompt, options=draft.options, answer={"correct": draft.answer},
                       provenance={"blueprint": {"kind": "vocabulary"}})
    assert b.lint_exercise(row) == from_draft


def test_accepted_options_are_parsed_defensively():
    reply = {"answers": [{"n": 0, "accepted": [1]}, {"n": 1, "accepted": [0, 2, True]}, {"n": 9, "accepted": [0]}, "x"]}
    assert b.parse_accepted(reply, 2) == {0: [1], 1: [0, 2]}
    assert b.parse_accepted("nope", 2) == {}


def test_provenance_records_what_a_reviewer_needs():
    draft = _draft(grammar_point="Inversion")
    prov = b.build_provenance(
        draft, model="m", original_order=draft.options, shuffled_order=list(reversed(draft.options)),
        original_pick="foreseen", shuffled_pick="foreseen", accepted=["foreseen"], lint_warnings=["w"], concept_ids=[],
    )
    assert prov["origin"] == "ai" and prov["prompt_version"] == "qbank-gen-v1"
    assert prov["blueprint"] == {"level": "C2", "kind": "grammar", "focus": "inversion"}
    assert prov["verification"]["accepted_options"] == ["foreseen"] and prov["lint_warnings"] == ["w"]
    assert prov["edited"] is False
