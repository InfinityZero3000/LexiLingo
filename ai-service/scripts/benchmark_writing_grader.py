"""Benchmark the lesson Writing grader against human-scored learner essays (ELLIPSE, CC BY 4.0).

Calls the real grader, so it spends Groq quota. Dry-run by default (prints the plan only).
    python scripts/benchmark_writing_grader.py --csv ELLIPSE_Final_github_train.csv --run --n 60
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.services.grader_benchmark import (  # noqa: E402
    PERTURBATIONS,
    agreement_summary,
    bootstrap_ci,
    quadratic_weighted_kappa,
    score_band,
    perturbation_summary,
    spearman,
    stratified_sample,
)
from api.services.writing_features import predict  # noqa: E402
from api.services.lesson_grader import LessonGradeRequest, grade_lesson  # noqa: E402

CRITERION_COLUMNS = {
    "grammar": "Grammar",
    "vocabulary": "Vocabulary",
    "coherence": "Cohesion",
}
MAX_CHARS = 7000


def load_groq_keys(path: Path) -> None:
    if os.getenv("GROQ_API_KEYS") or not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in {"GROQ_API_KEYS", "GROQ_API_KEY"} and value.strip():
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def load_rows(path: Path) -> list[dict[str, Any]]:
    csv.field_size_limit(sys.maxsize)
    rows = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            try:
                row["Overall"] = float(row["Overall"])
                for column in CRITERION_COLUMNS.values():
                    row[column] = float(row[column])
            except (KeyError, ValueError):
                continue
            if 20 <= len(row["full_text"].split()) and len(row["full_text"]) <= MAX_CHARS:
                rows.append(row)
    return rows


async def grade(text: str, prompt: str, cefr: str, index: int) -> dict[str, Any]:
    body = LessonGradeRequest(
        skill="writing",
        item_id=f"bench-{index}",
        item_revision=1,
        cefr=cefr,
        prompt=prompt,
        reference_variants=[],
        answer_text=text,
    )
    return (await grade_lesson(body)).model_dump(by_alias=True)


def first_words(text: str, count: int) -> str:
    return " ".join(text.split()[:count])


def write_dump(path: Path, sample: list[dict[str, Any]], graded: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "text_id", "words", "human_overall", "human_vocabulary", "human_grammar",
                "human_cohesion", "ai_score", "abstain_reason", "subscores", "feature_vocab",
                "feature_overall", "gender", "race_ethnicity", "ses", "grade", "prompt",
            ]
        )
        for row, g in zip(sample, graded):
            writer.writerow(
                [
                    row["text_id_kaggle"],
                    len(row["full_text"].split()),
                    row["Overall"],
                    row["Vocabulary"],
                    row["Grammar"],
                    row["Cohesion"],
                    "" if g["abstain"] else round(g["score"], 1),
                    g["abstain_reason"] or "",
                    json.dumps(g["subscores"]),
                    predict(row["full_text"], "vocabulary") or "",
                    predict(row["full_text"], "overall") or "",
                    row.get("gender", ""),
                    row.get("race_ethnicity", ""),
                    row.get("SES", ""),
                    row.get("grade", ""),
                    row.get("prompt", "")[:40],
                ]
            )


async def run(args: argparse.Namespace, rows: list[dict[str, Any]]) -> dict[str, Any]:
    sample = stratified_sample(rows, args.n, args.seed, lambda r: round(r["Overall"]))
    if args.short:
        sample = [{**r, "full_text": first_words(r["full_text"], args.short)} for r in sample]
    gate = asyncio.Semaphore(args.concurrency)

    async def one(text: str, prompt: str, index: int) -> dict[str, Any]:
        async with gate:
            result = await grade(text, prompt, args.cefr, index)
            await asyncio.sleep(args.delay)
            return result

    originals = await asyncio.gather(
        *(one(r["full_text"], r["prompt"], i) for i, r in enumerate(sample))
    )
    pairs = [(g["score"], r["Overall"]) for g, r in zip(originals, sample) if not g["abstain"]]
    criteria: dict[str, Any] = {}
    for key, column in CRITERION_COLUMNS.items():
        pts = [
            (g["subscores"][key], r[column])
            for g, r in zip(originals, sample)
            if not g["abstain"] and key in g["subscores"]
        ]
        criteria[key] = spearman([a for a, _ in pts], [h for _, h in pts])

    strong = [(i, r) for i, r in enumerate(sample) if r["Overall"] >= 4][: args.perturb_n]
    degraded: dict[str, list[float | None]] = {}
    for name, fn in PERTURBATIONS.items():
        results = await asyncio.gather(
            *(one(fn(r["full_text"], args.seed), r["prompt"], 10_000 + i) for i, r in strong)
        )
        degraded[name] = [None if g["abstain"] else g["score"] for g in results]
    base = [None if originals[i]["abstain"] else originals[i]["score"] for i, _ in strong]

    if args.dump:
        write_dump(args.dump, sample, list(originals))
    ai_scores = [a for a, _ in pairs]
    human_scores = [h for _, h in pairs]
    interval = bootstrap_ci(pairs, spearman)
    kappa = quadratic_weighted_kappa(
        [score_band(a) for a in ai_scores], [round(h) for h in human_scores]
    )

    reasons: dict[str, int] = {}
    for g in originals:
        if g["abstain"]:
            reasons[g["abstain_reason"]] = reasons.get(g["abstain_reason"], 0) + 1
    return {
        "essays": len(sample),
        "abstained": sum(1 for g in originals if g["abstain"]),
        "abstain_reasons": reasons,
        "agreement_overall": agreement_summary(pairs),
        "spearman_ci95": interval,
        "qwk_5_bands": kappa,
        "short_words": args.short or None,
        "criterion_spearman": criteria,
        "perturbations": perturbation_summary(base, degraded),
        "grader_version": originals[0]["grader_version"] if originals else None,
        "model": originals[0]["model"] if originals else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--n", type=int, default=60)
    parser.add_argument("--cefr", default="B1")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--perturb-n", type=int, default=12)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--delay", type=float, default=6.0)
    parser.add_argument("--run", action="store_true", help="call the grader (spends quota)")
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--dump", type=Path, help="write one CSV row per essay")
    parser.add_argument("--short", type=int, default=0, help="keep only the first N words")
    args = parser.parse_args()

    if args.run:
        load_groq_keys(Path.cwd() / ".env")
    rows = load_rows(args.csv)
    calls = args.n + args.perturb_n * len(PERTURBATIONS)
    print(f"{len(rows)} usable essays; plan: {args.n} graded + perturbations = ~{calls} calls")
    if not args.run:
        print("dry-run: add --run to call the grader")
        return
    report = asyncio.run(run(args, rows))
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if args.output_json:
        args.output_json.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
