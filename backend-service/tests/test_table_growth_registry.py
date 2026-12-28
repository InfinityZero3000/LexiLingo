"""Every table says how it grows (app/core/table_growth.py); a retention decision is never implicit."""

import re
from pathlib import Path

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.celery_app import celery_app
from app.core.database import Base
from app.core.table_growth import TABLE_GROWTH

RETENTION_DOC = Path(__file__).resolve().parents[2] / "docs" / "operations" / "DATA_RETENTION.md"
PLAIN = {"catalog", "bounded_per_user", "rollup"}
HOW_TO = (
    "Add the table to TABLE_GROWTH in backend-service/app/core/table_growth.py with one of: "
    "'catalog' (grows with admin work), 'bounded_per_user' (fixed rows per user), 'rollup' "
    "(bounded aggregate), 'pruned:<beat entry name>' (has a retention task), or "
    "'kept:DATA_RETENTION#<heading anchor>' (kept on purpose; the section says why), or "
    "'open:DATA_RETENTION#<heading anchor>' (grows with usage; add a numbered section to "
    "docs/operations/DATA_RETENTION.md saying what must move before pruning)."
)


def _anchors() -> set[str]:
    out = set()
    for line in RETENTION_DOC.read_text().splitlines():
        if line.startswith("## "):
            slug = re.sub(r"[^a-z0-9 _-]", "", line[3:].lower()).strip().replace(" ", "-")
            out.add(slug)
    return out


def test_every_table_declares_how_it_grows():
    missing = sorted(set(Base.metadata.tables) - set(TABLE_GROWTH))
    assert not missing, f"Tables with no growth decision: {missing}. {HOW_TO}"


def test_no_entry_for_a_table_that_does_not_exist():
    extra = sorted(set(TABLE_GROWTH) - set(Base.metadata.tables))
    assert not extra, (
        f"TABLE_GROWTH names tables that no model defines (renamed or dropped?): {extra}"
    )


def test_values_follow_the_grammar():
    bad = {
        t: v
        for t, v in TABLE_GROWTH.items()
        if v not in PLAIN and not re.fullmatch(r"pruned:[\w.-]+|(open|kept):DATA_RETENTION#[\w-]+", v)
    }
    assert not bad, f"Unknown growth class: {bad}. {HOW_TO}"


def test_pruned_entries_point_at_a_real_beat_task():
    schedule = celery_app.conf.beat_schedule
    known = set(schedule) | {spec["task"] for spec in schedule.values()}
    bad = {
        t: v
        for t, v in TABLE_GROWTH.items()
        if v.startswith("pruned:") and v.split(":", 1)[1] not in known
    }
    assert not bad, (
        f"'pruned:' must name an entry (or task path) of celery_app.conf.beat_schedule in "
        f"app/core/celery_app.py; not found: {bad}. Schedule the prune task first, or use 'open:'."
    )


def test_open_entries_point_at_a_heading_in_data_retention():
    anchors = _anchors()
    bad = {
        t: v
        for t, v in TABLE_GROWTH.items()
        if v.startswith(("open:", "kept:")) and v.split("#", 1)[1] not in anchors
    }
    assert not bad, (
        f"No '## ' heading in docs/operations/DATA_RETENTION.md matches: {bad}. "
        f"Add a numbered section (heading slug like '10-my_table'); known anchors: {sorted(anchors)}"
    )
