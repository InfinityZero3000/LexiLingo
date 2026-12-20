"""Collect and score human labels for the shadow lesson grader.

    venv/bin/python3 -m scripts.productive_grade_labels export --since 2026-12-21 --n 120 --out labels
    venv/bin/python3 -m scripts.productive_grade_labels evaluate --key labels/key.csv \
        --rater-a labels/rater_a.csv --rater-b labels/rater_b.csv

``export`` writes ``rater_sheet.csv`` (what a rater sees: no AI score, no user) and ``key.csv``
(what the evaluation needs). Copy the sheet twice, one per rater, and fill the four 0-3 columns.
Raters score without seeing the AI grade, so agreement means something. Only writing is exported:
no audio is kept, so read-aloud grades cannot be labelled until a consented recording sample exists.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.productive_grade_eval import (  # noqa: E402
    WRITING_CRITERIA,
    LabelledItem,
    agreement_report,
    asdict_report,
    load_graded_attempts,
    pseudonym,
)

SHEET_COLUMNS = ["sample_id", "cefr", "prompt", "answer", *WRITING_CRITERIA, "note"]
KEY_COLUMNS = ["sample_id", "ai_score", "ai_pass", "abstain", "abstain_reason", "rubric_version"]


def pick_sample(items: list[dict], n: int, seed: int = 42) -> list[dict]:
    """Stratified by outcome, so abstentions and low scores are not drowned by passes."""
    rng = random.Random(seed)
    strata: dict[str, list[dict]] = {"abstain": [], "low": [], "pass": []}
    for item in items:
        grade = item["grade"]
        if grade.get("abstain"):
            strata["abstain"].append(item)
        elif float(grade.get("score") or 0) >= 70:
            strata["pass"].append(item)
        else:
            strata["low"].append(item)
    picked: list[dict] = []
    per = max(1, n // 3)
    for group in strata.values():
        rng.shuffle(group)
        picked.extend(group[:per])
    rest = [i for g in strata.values() for i in g if i not in picked]
    rng.shuffle(rest)
    picked.extend(rest[: max(0, n - len(picked))])
    rng.shuffle(picked)
    return picked[:n]


def write_export(items: list[dict], out: Path, salt: str) -> int:
    out.mkdir(parents=True, exist_ok=True)
    writing = [i for i in items if i["skill"] == "writing" and (i["answer"] or "").strip()]
    with (out / "rater_sheet.csv").open("w", newline="") as sheet, (out / "key.csv").open("w", newline="") as key:
        sheet_w = csv.DictWriter(sheet, SHEET_COLUMNS)
        key_w = csv.DictWriter(key, KEY_COLUMNS)
        sheet_w.writeheader()
        key_w.writeheader()
        for item in writing:
            grade = item["grade"]
            sid = pseudonym(item["question_attempt_id"], salt)
            sheet_w.writerow({"sample_id": sid, "cefr": item["cefr"], "prompt": item["prompt"], "answer": item["answer"]})
            key_w.writerow(
                {
                    "sample_id": sid,
                    "ai_score": grade.get("score"),
                    "ai_pass": grade.get("pass"),
                    "abstain": grade.get("abstain"),
                    "abstain_reason": grade.get("abstain_reason") or "",
                    "rubric_version": grade.get("rubric_version") or "",
                }
            )
    return len(writing)


def read_ratings(path: Path) -> dict[str, int]:
    ratings: dict[str, int] = {}
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            values = [row.get(c, "").strip() for c in WRITING_CRITERIA]
            if not all(values):
                continue
            nums = [int(v) for v in values]
            if any(not 0 <= v <= 3 for v in nums):
                raise ValueError(f"rating outside 0-3 for {row['sample_id']}")
            ratings[row["sample_id"]] = sum(nums)
    return ratings


def read_key(path: Path) -> dict[str, dict]:
    with path.open(newline="") as handle:
        return {row["sample_id"]: row for row in csv.DictReader(handle)}


def build_items(key: dict[str, dict], a: dict[str, int], b: dict[str, int]) -> list[LabelledItem]:
    items = []
    for sid, row in key.items():
        if sid not in a or sid not in b or row["abstain"].lower() == "true" or not row["ai_score"]:
            continue
        items.append(
            LabelledItem(
                ai_score=float(row["ai_score"]),
                ai_passed=row["ai_pass"].lower() == "true",
                rater_a=a[sid],
                rater_b=b[sid],
            )
        )
    return items


async def _export(args: argparse.Namespace) -> None:
    from app.core.database import AsyncSessionLocal

    since = datetime.fromisoformat(args.since).replace(tzinfo=UTC)
    async with AsyncSessionLocal() as db:
        items = await load_graded_attempts(db, since, datetime.now(UTC) + timedelta(days=1))
    salt = os.environ.get("LABEL_SALT") or "lexilingo-labels"
    count = write_export(pick_sample(items, args.n), Path(args.out), salt)
    print(f"wrote {count} writing samples to {args.out}/ (rater_sheet.csv, key.csv)")


def _evaluate(args: argparse.Namespace) -> None:
    items = build_items(read_key(Path(args.key)), read_ratings(Path(args.rater_a)), read_ratings(Path(args.rater_b)))
    if not items:
        raise SystemExit("no sample has a grade and two complete ratings")
    report = agreement_report(items)
    print(json.dumps(asdict_report(report), indent=2, default=list))
    if report.rater_disagreements:
        print(f"{report.rater_disagreements} samples differ by more than 2 points between raters: adjudicate before trusting the numbers")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export")
    exp.add_argument("--since", required=True)
    exp.add_argument("--n", type=int, default=120)
    exp.add_argument("--out", default="labels")
    ev = sub.add_parser("evaluate")
    ev.add_argument("--key", required=True)
    ev.add_argument("--rater-a", required=True)
    ev.add_argument("--rater-b", required=True)
    args = parser.parse_args()
    if args.command == "export":
        asyncio.run(_export(args))
    else:
        _evaluate(args)


if __name__ == "__main__":
    main()
