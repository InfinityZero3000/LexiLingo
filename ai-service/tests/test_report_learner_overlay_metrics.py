from scripts.report_learner_overlay_metrics import aggregate, render


def _row(**kw):
    return {"learner_states_found": 0, "struggling_hint": False, "overlay_reordered": False,
            "prereq_known": 0, "prereq_min_readiness": None, "prereq_reason": None,
            "prereq_ms": 1.0, "reference_chars": 100, "learner_state_ms": 10.0, "cache_hit": False, **kw}


ROWS = [
    _row(learner_states_found=3, struggling_hint=True, overlay_reordered=True, prereq_known=1, prereq_min_readiness=0.4),
    _row(learner_states_found=1, overlay_reordered=True, learner_states_late=2),
    _row(prereq_reason="timeout"),
    _row(learner_states_found=5, learner_state_degraded=True),
    _row(cache_hit=True, learner_states_found=9),
    {"cache_hit": False, "latency_ms": 5},
]


def test_shares_count_only_fresh_instrumented_turns():
    report = aggregate(ROWS)

    assert (report["turns"], report["not_instrumented"], report["cache_hits"], report["fresh_turns"]) == (6, 1, 1, 4)
    shares = {key: item["count"] for key, item in report["shares"].items()}
    assert shares == {
        "learner_state_found": 3, "late_state_found": 1, "struggling_hint": 1, "evidence_reordered": 2,
        "prerequisite_signal": 1, "learner_state_degraded": 1,
    }
    assert report["shares"]["learner_state_found"]["share"] == 0.75
    assert report["prereq_reasons"] == {"timeout": 1}
    assert report["prereq_min_readiness"]["n"] == 1 and report["prereq_ms"]["mean"] == 1.0


def test_an_empty_window_reports_n_a_instead_of_dividing_by_zero():
    report = aggregate([])

    assert report["fresh_turns"] == 0
    assert all(item["share"] is None for item in report["shares"].values())
    assert "n/a" in render(report)


def test_the_table_lists_every_signal():
    text = render(aggregate(ROWS))

    for label in ("learner state found", "state found by late read", "struggling hint in prompt", "evidence reordered by overlay", "prerequisite signal"):
        assert label in text
    assert "75.0%" in text
