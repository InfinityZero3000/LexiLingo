"""Benchmark the read-aloud Speaking grader against expert scores (speechocean762, CC BY 4.0).

Runs the real `grade_lesson` path (magic check, decode, STT, WER) with the pronunciation
model the service uses (`PRONUNCIATION_MODEL`, default tiny.en, CPU int8). No API quota.
speechocean762: https://www.openslr.org/101 (5 experts per utterance; 0-10 scores).

    python scripts/benchmark_speaking_grader.py --root <extracted dir> --split test --n 300 --run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from starlette.datastructures import UploadFile  # noqa: E402

from api.services import lesson_grader  # noqa: E402
from api.services.grader_benchmark import (  # noqa: E402
    bootstrap_ci,
    spearman,
    stratified_sample,
)
from api.services.lesson_grader import LessonGradeRequest  # noqa: E402
from api.services.short_clip_stt import transcribe_short_clip  # noqa: E402

TARGETS = ("accuracy", "fluency", "prosodic", "total")
CLEAR_POOR_MAX = 4
PASS_SCORE = lesson_grader.PASS_SCORE


class LocalGateway:
    def __init__(self, verifier: Any) -> None:
        self._verifier = verifier

    async def invoke(
        self, name: str, method: str, payload: dict[str, Any], timeout: int
    ) -> dict[str, Any]:
        started = time.monotonic()
        result = await self._verifier.transcribe_path(
            payload["path"], payload["language"]
        )
        return {
            "success": True,
            "data": result,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }


def read_pairs(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split(None, 1)
        if parts:
            pairs[parts[0]] = parts[1] if len(parts) > 1 else ""
    return pairs


def load_rows(root: Path, split: str) -> list[dict[str, Any]]:
    scores = json.loads((root / "resource" / "scores.json").read_text(encoding="utf-8"))
    wavs = read_pairs(root / split / "wav.scp")
    speakers = read_pairs(root / split / "utt2spk")
    ages = read_pairs(root / split / "spk2age")
    rows = []
    for uid, path in wavs.items():
        if uid not in scores or not (root / path).exists():
            continue
        age = ages.get(
            speakers.get(uid, ""), ages.get(speakers.get(uid, "").lstrip("0"), "")
        )
        group = (
            "unknown" if not age.isdigit() else ("child" if int(age) < 18 else "adult")
        )
        rows.append({"id": uid, **scores[uid], "wav": root / path, "age_group": group})
    return rows


async def grade(
    gateway: LocalGateway, text: str, wav: Path, index: int
) -> dict[str, Any]:
    async def loader() -> LocalGateway:
        return gateway

    async def transcribe(audio: UploadFile, **kwargs: Any) -> Any:
        return await transcribe_short_clip(audio, gateway_loader=loader, **kwargs)

    body = LessonGradeRequest(
        skill="speaking",
        item_id=f"speech-{index}",
        item_revision=1,
        cefr="B1",
        prompt="Read the sentence aloud.",
        reference_variants=[text],
    )
    upload = UploadFile(file=BytesIO(wav.read_bytes()), filename=wav.name)
    original = lesson_grader.transcribe_short_clip
    lesson_grader.transcribe_short_clip = transcribe
    try:
        return (await lesson_grader.grade_lesson(body, audio=upload)).model_dump(
            by_alias=True
        )
    finally:
        lesson_grader.transcribe_short_clip = original


async def run(args: argparse.Namespace) -> dict[str, Any]:
    from api.services.stt.engines.faster_whisper import FasterWhisperVerifier

    rows = load_rows(args.root, args.split)
    sample = stratified_sample(rows, args.n, args.seed, lambda r: int(r["total"]) // 2)
    verifier = FasterWhisperVerifier(
        os.getenv("PRONUNCIATION_MODEL", "tiny.en"),
        device="cpu",
        compute_type="int8",
        beam_size=5,
    )
    await verifier.load()
    gateway = LocalGateway(verifier)
    graded = [
        await grade(gateway, r["text"], r["wav"], i) for i, r in enumerate(sample)
    ]

    kept = [(g, r) for g, r in zip(graded, sample) if not g["abstain"]]
    report: dict[str, Any] = {
        "model": os.getenv("PRONUNCIATION_MODEL", "tiny.en"),
        "split": args.split,
        "utterances": len(sample),
        "abstained": len(sample) - len(kept),
        "abstain_reasons": {},
        "spearman": {},
        "spearman_ci95_total": None,
    }
    for g in graded:
        if g["abstain"]:
            reasons = report["abstain_reasons"]
            reasons[g["abstain_reason"]] = reasons.get(g["abstain_reason"], 0) + 1
    for target in TARGETS:
        report["spearman"][target] = spearman(
            [g["score"] for g, _ in kept], [r[target] for _, r in kept]
        )
    report["spearman_ci95_total"] = bootstrap_ci(
        [(g["score"], r["total"]) for g, r in kept], spearman
    )
    poor = [g for g, r in kept if r["total"] <= CLEAR_POOR_MAX]
    report["clear_poor_n"] = len(poor)
    report["clear_poor_pass_rate"] = (
        sum(1 for g in poor if g["score"] >= PASS_SCORE) / len(poor) if poor else None
    )
    good = [g for g, r in kept if r["total"] >= 8]
    report["clear_good_n"] = len(good)
    report["clear_good_fail_rate"] = (
        sum(1 for g in good if g["score"] < PASS_SCORE) / len(good) if good else None
    )
    by_age: dict[str, list[tuple[float, float]]] = {}
    for g, r in kept:
        by_age.setdefault(str(r.get("age_group", "unknown")), []).append(
            (g["score"], r["total"])
        )
    report["by_group"] = {
        key: {"n": len(v), "spearman": spearman([a for a, _ in v], [b for _, b in v])}
        for key, v in by_age.items()
    }
    if args.dump:
        args.dump.write_text(
            "id,total,accuracy,fluency,ai_score,abstain_reason\n"
            + "\n".join(
                f"{r['id']},{r['total']},{r['accuracy']},{r['fluency']},"
                f"{'' if g['abstain'] else round(g['score'], 1)},{g['abstain_reason'] or ''}"
                for g, r in zip(graded, sample)
            ),
            encoding="utf-8",
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--split", default="test")
    parser.add_argument("--n", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--run", action="store_true", help="transcribe (CPU, several minutes)"
    )
    parser.add_argument("--dump", type=Path)
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args()
    if not args.run:
        print("dry-run: add --run to transcribe the sample on CPU")
        return
    text = json.dumps(asyncio.run(run(args)), indent=2)
    print(text)
    if args.output_json:
        args.output_json.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
