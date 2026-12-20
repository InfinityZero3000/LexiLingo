"""Agreement metrics, coverage and the label round trip for the shadow lesson grader."""

import csv

import pytest

from app.services.productive_grade_eval import (
    MIN_LABELLED,
    GradeRow,
    LabelledItem,
    agreement_report,
    coverage_report,
    mean_abs_error,
    quadratic_weighted_kappa,
    row_from_grade,
)
from scripts.productive_grade_labels import (
    build_items,
    pick_sample,
    read_key,
    read_ratings,
    write_export,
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


def test_coverage_counts_abstentions_by_reason_and_scores_by_cell():
    rows = [
        row_from_grade("writing", "A2", {"score": 80.0, "pass": True}),
        row_from_grade("writing", "A2", {"score": 40.0, "pass": False}),
        row_from_grade("writing", "B1", {"abstain": True, "abstain_reason": "stuffing", "score": 0}),
        row_from_grade("speaking", "A1", {"score": float("nan")}),
    ]
    report = coverage_report(rows)
    assert (report["n"], report["graded"], report["abstained"]) == (4, 2, 2)
    assert report["abstain_reasons"] == {"stuffing": 1, "invalid_score": 1}
    cell = next(c for c in report["by_skill_cefr"] if c["cefr"] == "A2")
    assert cell["mean_score"] == 60.0 and cell["pass_rate"] == 0.5


def test_an_abstention_never_carries_a_score():
    row = row_from_grade("writing", "A1", {"abstain": True, "abstain_reason": "timeout", "score": 55})
    assert row == GradeRow("writing", "A1", None, True, "timeout", None)


def _grade(score, abstain=False):
    return {"score": score, "pass": score >= 70, "abstain": abstain, "abstain_reason": "x" if abstain else None,
            "rubric_version": "cefr-writing-v1"}


def test_export_hides_the_ai_score_and_the_user_and_round_trips(tmp_path):
    items = [
        {"question_attempt_id": f"qa{i}", "user_id": "secret-user", "skill": "writing", "cefr": "A2",
         "prompt": "Write about your day.", "answer": f"I woke up {i}.", "grade": _grade(75.0 if i % 2 else 30.0)}
        for i in range(6)
    ] + [{"question_attempt_id": "sp", "user_id": "u", "skill": "speaking", "cefr": "A1", "prompt": "p",
          "answer": "hello", "grade": _grade(90.0)}]
    assert write_export(items, tmp_path, salt="s") == 6

    sheet = (tmp_path / "rater_sheet.csv").read_text()
    assert "secret-user" not in sheet and "75.0" not in sheet and "ai_score" not in sheet

    key = read_key(tmp_path / "key.csv")
    rated = tmp_path / "a.csv"
    with (tmp_path / "rater_sheet.csv").open(newline="") as src, rated.open("w", newline="") as dst:
        reader = csv.DictReader(src)
        writer = csv.DictWriter(dst, reader.fieldnames)
        writer.writeheader()
        for row in reader:
            row.update(task_fulfilment=2, coherence=2, grammar=2, vocabulary=2)
            writer.writerow(row)
    ratings = read_ratings(rated)
    assert set(ratings.values()) == {8}
    built = build_items(key, ratings, ratings)
    assert len(built) == 6 and all(i.rater_a == 8 for i in built)


def test_rating_outside_the_scale_is_refused(tmp_path):
    path = tmp_path / "r.csv"
    path.write_text("sample_id,task_fulfilment,coherence,grammar,vocabulary\ns1,4,1,1,1\n")
    with pytest.raises(ValueError):
        read_ratings(path)


def test_sample_keeps_abstentions_and_low_scores_in_view():
    items = [{"grade": _grade(90.0)} for _ in range(30)] + [{"grade": _grade(20.0)} for _ in range(5)] + [
        {"grade": _grade(0, abstain=True)} for _ in range(5)
    ]
    picked = pick_sample(items, 15)
    assert sum(1 for i in picked if i["grade"]["abstain"]) == 5
    assert sum(1 for i in picked if not i["grade"]["abstain"] and i["grade"]["score"] < 70) == 5
