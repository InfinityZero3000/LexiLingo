import pytest

from api.services.grader_benchmark import (
    agreement_summary,
    average_ranks,
    bootstrap_ci,
    quadratic_weighted_kappa,
    score_band,
    perturbation_summary,
    shuffle_words,
    spearman,
    stratified_sample,
)


def test_average_ranks_ties() -> None:
    assert average_ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]


def test_spearman_perfect_inverse_and_degenerate() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 1, 1], [1, 2, 3]) is None
    assert spearman([1, 2], [1, 2]) is None


def test_stratified_sample_balances_groups_and_is_seeded() -> None:
    rows = [{"k": k, "i": i} for k in (1, 2, 3) for i in range(20)]
    a = stratified_sample(rows, 9, 42, lambda r: r["k"])
    assert sorted(r["k"] for r in a) == [1, 1, 1, 2, 2, 2, 3, 3, 3]
    assert a == stratified_sample(rows, 9, 42, lambda r: r["k"])


def test_agreement_summary_flags_clear_fail_passes() -> None:
    pairs = [(90.0, 5.0), (80.0, 1.5), (20.0, 1.0), (60.0, 3.0)]
    report = agreement_summary(pairs)
    assert report["clear_fail_n"] == 2
    assert report["clear_fail_pass_rate"] == 0.5
    assert report["spearman"] is not None


def test_perturbation_summary_counts_drops_and_abstains() -> None:
    report = perturbation_summary(
        [90.0, 85.0, None, 80.0], {"x": [40.0, None, 10.0, 78.0]}
    )["x"]
    assert report == {"n": 3, "abstained": 1, "dropped_by_min": 1, "still_passing": 1}


def test_shuffle_words_keeps_the_same_words() -> None:
    text = "one two three four five six seven"
    shuffled = shuffle_words(text, 1)
    assert sorted(shuffled.split()) == sorted(text.split())
    assert shuffled == shuffle_words(text, 1)


def test_score_band_maps_zero_to_hundred_onto_one_to_five() -> None:
    assert [score_band(v) for v in (0, 24, 50, 76, 100)] == [1, 2, 3, 4, 5]


def test_qwk_perfect_chance_and_empty() -> None:
    assert quadratic_weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == pytest.approx(1.0)
    assert quadratic_weighted_kappa([1, 5, 1, 5], [5, 1, 5, 1]) < 0
    assert quadratic_weighted_kappa([], []) is None
    assert quadratic_weighted_kappa([3, 3, 3], [3, 3, 3]) is None


def test_bootstrap_ci_brackets_the_estimate_and_needs_enough_pairs() -> None:
    pairs = [(float(i), float(i) + (i % 3)) for i in range(40)]
    low, high = bootstrap_ci(pairs, spearman, resamples=300)
    assert low <= spearman([a for a, _ in pairs], [b for _, b in pairs]) <= high
    assert bootstrap_ci(pairs[:5], spearman) is None
