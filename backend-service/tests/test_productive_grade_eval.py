"""Agreement metrics, coverage and the label round trip for the shadow lesson grader."""

import uuid

import pytest

from app.services.productive_grade_eval import (
    HOLDOUT_SHARE,
    MIN_DOUBLE_RATED,
    MIN_HUMAN_FAILED,
    MIN_LABELLED,
    LabelledItem,
    agreement_report,
    mean_abs_error,
    promotion_verdict,
    quadratic_weighted_kappa,
    split_for_user,
)


def test_kappa_is_one_for_identical_and_low_for_opposed_ratings():
    same = [0, 3, 6, 9, 12, 5, 7]
    assert quadratic_weighted_kappa(same, same, 0, 12) == pytest.approx(1.0)
    flipped = [12 - x for x in same]
    assert quadratic_weighted_kappa(same, flipped, 0, 12) < 0


def test_kappa_is_none_when_one_side_never_varies():
    assert quadratic_weighted_kappa([6, 6, 6], [6, 6, 6], 0, 12) is None


def test_mae_and_length_check():
    assert mean_abs_error([10, 20], [20, 20]) == 5
    with pytest.raises(ValueError):
        mean_abs_error([1], [1, 2])


def _items(n: int, ai_offset: float = 0.0) -> list[LabelledItem]:
    out = []
    for i in range(n):
        total = i % 13
        human = 100 * total / 12
        ai = min(100.0, max(0.0, human + ai_offset))
        out.append(LabelledItem(ai_score=ai, ai_passed=ai >= 70, rater_a=total, rater_b=total))
    return out


def test_too_few_labels_gives_no_decision():
    report = agreement_report(_items(MIN_LABELLED - 1))
    assert report.gates == {"mae": None, "kappa": None, "false_pass": None}
    assert "no decision" in report.verdict


def test_a_grader_that_tracks_people_passes_the_gate_but_still_needs_holdout():
    report = agreement_report(_items(MIN_LABELLED * 8))
    assert report.mae == pytest.approx(0, abs=1.5)
    assert all(report.gates.values())
    assert "held-out" in report.verdict


def test_a_lenient_grader_fails_on_false_passes():
    report = agreement_report(_items(MIN_LABELLED * 3, ai_offset=40))
    assert report.gates["false_pass"] is False
    assert report.false_passes > 0
    assert report.verdict == "gate failed; keep shadow"


GV, RV = "lesson-grader-v2", "cefr-writing-v1"


def _labelled(n: int, *, double: int | None = None, split="holdout", gv=GV, rv=RV, ai_offset=0.0, noisy=False, lo=0, hi=12):
    """n items whose AI score tracks the human total; `double` of them carry a second rater.

    `noisy`: the two raters sit 2 points either side of the total, so their consensus is the total
    (the AI still tracks it) while they disagree with each other.
    """
    double = n if double is None else double
    out = []
    for i in range(n):
        total = i % 9 + 2 if noisy else lo + i % (hi - lo + 1)
        ai = min(100.0, max(0.0, 100 * total / 12 + ai_offset))
        a, second = total, (total if i < double else None)
        if noisy:
            sign = 1 if i % 2 else -1
            a, second = total + 2 * sign, (total - 2 * sign if i < double else None)
        out.append(
            LabelledItem(ai_score=ai, ai_passed=ai >= 70, rater_a=a, rater_b=second,
                         split=split, grader_version=gv, rubric_version=rv)
        )
    return out


@pytest.mark.parametrize(
    ("name", "items", "expected"),
    [
        ("under the minimum", _labelled(MIN_LABELLED - 1), "insufficient"),
        ("calibration items never count", _labelled(MIN_LABELLED * 8, split="calibration"), "insufficient"),
        ("an older grader version never counts", _labelled(MIN_LABELLED * 8, gv="lesson-grader-v1"), "insufficient"),
        ("an older rubric never counts", _labelled(MIN_LABELLED * 8, rv="cefr-writing-v0"), "insufficient"),
        ("the grader passed nobody", _labelled(MIN_LABELLED * 8, hi=7), "insufficient"),
        ("the grader passed almost nobody", _labelled(MIN_LABELLED * 3, hi=9), "insufficient"),
        ("people failed nobody", _labelled(MIN_LABELLED * 8, lo=9), "insufficient"),
        ("one rater can never pass", _labelled(MIN_LABELLED * 8, double=0), "inconclusive"),
        ("too few double-rated", _labelled(MIN_LABELLED * 8, double=MIN_DOUBLE_RATED - 1), "inconclusive"),
        ("raters who disagree", _labelled(MIN_LABELLED * 8, noisy=True), "inconclusive"),
        ("a lenient grader fails", _labelled(MIN_LABELLED * 3, ai_offset=40), "failed"),
        ("all gates, enough raters", _labelled(MIN_LABELLED * 8), "passed"),
        ("the minimum number of double-rated", _labelled(MIN_LABELLED * 8, double=MIN_DOUBLE_RATED), "passed"),
    ],
)
def test_promotion_verdict_table(name, items, expected):
    verdict, reasons = promotion_verdict(items, grader_version=GV, rubric_version=RV)
    assert verdict == expected, (name, reasons)
    assert (verdict == "passed") == (reasons == [])


def test_too_few_human_fails_is_not_a_failed_gate_when_no_false_pass_was_seen():
    """Few human-failed items cannot bound the false-pass rate; that is 'not enough', not evidence of a bad grader."""
    items = _labelled(MIN_LABELLED * 8, lo=0, hi=12)
    few_fails = [i for i in items if i.rater_a >= 9] + [i for i in items if i.rater_a < 9][: MIN_HUMAN_FAILED + 10]
    verdict, reasons = promotion_verdict(few_fails, grader_version=GV, rubric_version=RV)
    assert verdict == "inconclusive" and any("human-failed" in r for r in reasons)


def test_mixed_versions_only_count_the_current_holdout():
    held = _labelled(MIN_LABELLED * 8)
    noise = _labelled(MIN_LABELLED * 8, ai_offset=60, gv="lesson-grader-v1") + _labelled(500, ai_offset=60, split="calibration")
    assert promotion_verdict(held + noise, grader_version=GV, rubric_version=RV).verdict == "passed"


def test_one_rater_report_says_agreement_is_not_measurable():
    report = agreement_report(_labelled(MIN_LABELLED, double=0))
    assert report.rater_kappa is None and report.double_rated == 0 and report.rater_disagreements == 0
    assert report.n == MIN_LABELLED and report.mae == pytest.approx(0, abs=1.5)


def test_split_is_stable_per_learner_and_near_the_holdout_share():
    user = uuid.uuid4()
    assert split_for_user(user) == split_for_user(str(user))
    holdout = sum(split_for_user(uuid.UUID(int=i)) == "holdout" for i in range(2000))
    assert abs(holdout / 2000 - HOLDOUT_SHARE / 100) < 0.05
