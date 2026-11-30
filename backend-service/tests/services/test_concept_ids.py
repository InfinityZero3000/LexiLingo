import pytest

from app.services.concept_ids import canonical_concept_id, is_canonical


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("concept:vocab.word.negotiate", "vocab:negotiate"),
        ("concept:vocab.word.look_up", "vocab:look_up"),
        ("concept:grammar.past_simple", "grammar:past_simple"),
        ("concept:error.preposition_confusion", "error:preposition_confusion"),
        ("vocab:negotiate", "vocab:negotiate"),
        ("grammar:past_simple", "grammar:past_simple"),
        ("skill:writing", "skill:writing"),
        ("concept:function.turn_taking", "concept:function.turn_taking"),
        ("concept:vocab.travel", "concept:vocab.travel"),
        ("concept:grammar.", "concept:grammar."),
        ("  concept:grammar.articles_a_an ", "grammar:articles_a_an"),
    ],
)
def test_canonical_concept_id(raw: str, expected: str) -> None:
    assert canonical_concept_id(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["concept:vocab.word.x", "concept:grammar.y", "vocab:z", "skill:writing", "concept:phrase.a"],
)
def test_canonical_is_idempotent(raw: str) -> None:
    once = canonical_concept_id(raw)
    assert canonical_concept_id(once) == once
    assert is_canonical(once)
