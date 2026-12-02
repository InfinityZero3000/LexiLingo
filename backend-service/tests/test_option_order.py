"""Choice options reach the learner in an order that does not give the answer away."""
from collections import Counter

from app.services.option_order import learner_option_order


def test_the_same_exercise_always_shows_the_same_order():
    options = ["weather", "appointment", "umbrella", "borrow"]
    first = learner_option_order("ex-1", "multiple_choice", options)

    assert first == learner_option_order("ex-1", "multiple_choice", options)
    assert sorted(first) == sorted(options)


def test_the_answer_lands_on_every_position_about_equally():
    # Stored content had the answer first or second 84% of the time.
    options = ["right", "w1", "w2", "w3"]
    seen = Counter(
        learner_option_order(f"ex-{n}", "multiple_choice", options).index("right") for n in range(2000)
    )
    assert all(400 < seen[p] < 600 for p in range(4)), seen


def test_true_false_pairs_and_word_banks_keep_their_order():
    for ui_type in ("true_or_false", "match_word_to_meaning", "arrange_the_sentence"):
        assert learner_option_order("ex-1", ui_type, ["a", "b", "c"]) == ["a", "b", "c"]
