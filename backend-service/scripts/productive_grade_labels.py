"""Print the agreement between the shadow writing grader and the human labels.

    venv/bin/python3 -m scripts.productive_grade_labels evaluate

Labels are collected in the admin tool (Productive labels page, `/admin/productive-labels`), blind to the
model's grade. This reads the same aggregates as `GET /admin/productive-labels/report`, including
`promotion_verdict`: nothing here switches the grade on.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.productive_labels import build_report  # noqa: E402


async def _evaluate() -> None:
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        report = await build_report(db)
    print(json.dumps(report, indent=2, default=list))
    agreement = report["agreement"]
    if agreement and agreement["rater_kappa"] is None:
        print("rater agreement is not measurable: no item has been rated by two people yet")
    print(f"promotion verdict: {report['verdict']}" + "".join(f"\n  - {r}" for r in report["reasons"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_subparsers(dest="command", required=True).add_parser("evaluate")
    parser.parse_args()
    asyncio.run(_evaluate())


if __name__ == "__main__":
    main()
