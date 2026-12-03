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


def test_true_false_keeps_its_order():
    assert learner_option_order("ex-1", "true_or_false", ["True", "False"]) == ["True", "False"]


def test_pair_halves_are_shuffled_separately():
    # Stored keys-then-values in answer order: unshuffled, the API paired i with n+i.
    options = ["a", "b", "c", "d", "e", "1", "2", "3", "4", "5"]
    out = learner_option_order("ex-1", "match_word_to_meaning", options)
    assert out == learner_option_order("ex-1", "match_word_to_meaning", options)
    assert sorted(out[:5]) == options[:5] and sorted(out[5:]) == options[5:]
    aligned = sum(options.index(out[5 + i]) - 5 == options.index(out[i]) for i in range(5))
    assert aligned < 5


def test_pairs_never_all_line_up():
    # Two pairs shuffled independently lined up for half of all exercises.
    for size in (2, 3):
        options = [f"k{i}" for i in range(size)] + [f"v{i}" for i in range(size)]
        for n in range(300):
            out = learner_option_order(f"ex-{n}", "categorization", options)
            keys = [int(o[1:]) for o in out[:size]]
            values = [int(o[1:]) for o in out[size:]]
            assert keys != values, (n, out)


def test_a_word_bank_never_arrives_in_sentence_order():
    words = ["she", "reads", "every", "day"]
    for n in range(200):
        assert learner_option_order(f"ex-{n}", "arrange_the_sentence", words) != words
