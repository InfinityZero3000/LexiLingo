"""Calibrate QUESTION_SIM_MIN / QUESTION_MARGIN_MIN for the question -> concept mapper. Dry-run by default."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _card_common import BudgetExhausted, GroqClient, TokenBudget, parse_json  # noqa: E402
from api.services.trace_cag.concept_cards import (  # noqa: E402
    CARD_CONCEPT_DESCRIPTIONS,
    QUESTION_MARGIN_MIN,
    QUESTION_SIM_MIN,
    card_concepts,
    description_text,
    rank_vector,
)

SEED = 42
LEVELS = ("A1", "A2", "B1", "B2")
PER_CONCEPT = 8
NEGATIVES = 80
PRECISION_TARGET = 0.90
# Not measured: ~0.7k per concept call (20) + ~0.9k per negatives call (4).
EST_TOKENS = 20 * 700 + 4 * 900
NEGATIVE_KINDS = {
    "greeting": "greetings and thanks",
    "small_talk": "small talk about the learner's day, hobbies or feelings",
    "vocabulary": "questions about the meaning or use of one vocabulary word",
    "other_grammar": (
        "questions about English grammar topics NOT in this list: articles, plurals, possessive 's, past simple, "
        "passive voice, comparatives, conjunctions, phrasal verbs, gerund/infinitive, word order, "
        "subject-verb agreement, prepositions (i.e. ask about present perfect continuous, conditionals, "
        "reported speech, relative clauses, modal verbs, future forms)"
    ),
}

ChatFn = Callable[[list[dict[str, str]]], Awaitable[str | None]]


def label_name(concept_id: str) -> str:
    return concept_id.split(".", 1)[-1].replace("_", " ")


def positives_prompt(concept_id: str) -> str:
    return (
        f"Write {PER_CONCEPT} different messages in which an English learner asks a tutor to explain '{label_name(concept_id)}' "
        f"({CARD_CONCEPT_DESCRIPTIONS[concept_id].split('.')[0]}). Two each for CEFR {', '.join(LEVELS)}. "
        "Mix correct English with the broken or Vietnamese-flavoured English a Vietnamese learner types, and a few with "
        "a Vietnamese phrase inside. Do not name the concept exactly every time. "
        'Return JSON: {"items": [{"text": str, "level": str}]}.'
    )


def negatives_prompt(kind: str, n: int) -> str:
    return (
        f"Write {n} different short messages an English learner (CEFR A1-B2, often Vietnamese) might send a tutor: "
        f"{NEGATIVE_KINDS[kind]}. None may ask about the topics: articles, plurals, possessive, past simple, passive, "
        "comparatives, conjunctions, phrasal verbs, gerund/infinitive, word order, agreement, prepositions "
        "(unless this kind is the other-grammar kind). "
        'Return JSON: {"items": [{"text": str, "level": str}]}.'
    )


def _items(raw: str | None) -> list[dict[str, str]]:
    data = parse_json(raw) or {}
    return [
        {"text": str(i["text"]).strip(), "level": str(i.get("level") or "")}
        for i in data.get("items") or []
        if isinstance(i, dict) and str(i.get("text") or "").strip()
    ]


async def generate_data(chat: ChatFn, concepts: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for cid in concepts:
        for item in _items(await chat([{"role": "user", "content": positives_prompt(cid)}]))[:PER_CONCEPT]:
            rows.append({**item, "label": cid, "kind": "positive"})
    per_kind = NEGATIVES // len(NEGATIVE_KINDS)
    for kind in NEGATIVE_KINDS:
        for item in _items(await chat([{"role": "user", "content": negatives_prompt(kind, per_kind)}]))[:per_kind]:
            rows.append({**item, "label": None, "kind": kind})
    return rows


def split_rows(rows: list[dict[str, Any]], seed: int = SEED) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Seeded 50/50 split, stratified by label so every concept and negative kind lands in both halves."""
    rng = random.Random(seed)
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(r.get("label") or r["kind"], []).append(r)
    calib: list[dict[str, Any]] = []
    test: list[dict[str, Any]] = []
    for key in sorted(groups):
        g = groups[key][:]
        rng.shuffle(g)
        half = (len(g) + 1) // 2
        calib += g[:half]
        test += g[half:]
    return calib, test


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def evaluate(ranked: list[dict[str, Any]], sim_min: float, margin_min: float) -> dict[str, Any]:
    """precision = correct / mapped (a mapped negative is wrong); coverage = correct / positives."""
    mapped = correct = n_pos = 0
    wrong: list[dict[str, Any]] = []
    for r in ranked:
        is_pos = r["label"] is not None
        n_pos += is_pos
        if r["sim"] >= sim_min and r["margin"] >= margin_min:
            mapped += 1
            if is_pos and r["pred"] == r["label"]:
                correct += 1
            else:
                wrong.append({"text": r["text"], "label": r["label"], "pred": r["pred"], "sim": round(r["sim"], 3)})
    return {"n": len(ranked), "n_pos": n_pos, "mapped": mapped, "correct": correct,
            "precision": correct / mapped if mapped else None, "coverage": correct / n_pos if n_pos else 0.0, "wrong": wrong}


def choose_thresholds(ranked: list[dict[str, Any]], target: float = PRECISION_TARGET) -> tuple[float, float] | None:
    """Max coverage with precision >= target; ties go to higher precision, then the stricter pair."""
    best: tuple[tuple[float, float, float, float], tuple[float, float]] | None = None
    for s in range(20, 91):
        for m in range(0, 31):
            sim_min, margin_min = s / 100, m / 100
            e = evaluate(ranked, sim_min, margin_min)
            if not e["mapped"] or e["precision"] < target:
                continue
            score = (e["coverage"], e["precision"], sim_min, margin_min)
            if best is None or score > best[0]:
                best = (score, (sim_min, margin_min))
    return best[1] if best else None


def confusion(wrong: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter((w["label"] or "(negative)", w["pred"]) for w in wrong)
    return [{"label": a, "predicted": b, "count": c} for (a, b), c in counts.most_common()]


def rank_rows(rows: list[dict[str, Any]], embedder: Any) -> list[dict[str, Any]]:
    ids = sorted(card_concepts())
    matrix = embedder.embed_texts([description_text(i) for i in ids], allow_cloud=False)
    vecs = embedder.embed_texts([r["text"] for r in rows], allow_cloud=False)
    out = []
    for r, v in zip(rows, vecs):
        pred, sim, margin = rank_vector(v, matrix, ids)
        out.append({**r, "pred": pred, "sim": sim, "margin": margin})
    return out


def build_report(calib: list[dict[str, Any]], test: list[dict[str, Any]]) -> dict[str, Any]:
    chosen = choose_thresholds(calib)
    used = chosen or (QUESTION_SIM_MIN, QUESTION_MARGIN_MIN)
    held = evaluate(test, *used)
    plo, phi = wilson(held["correct"], held["mapped"])
    clo, chi = wilson(held["correct"], held["n_pos"])
    return {
        "seed": SEED, "precision_target": PRECISION_TARGET,
        "thresholds": {"sim_min": used[0], "margin_min": used[1], "calibrated": chosen is not None},
        "calib": {k: v for k, v in evaluate(calib, *used).items() if k != "wrong"},
        "test": {
            "n": held["n"], "n_pos": held["n_pos"], "mapped": held["mapped"], "correct": held["correct"],
            "precision": held["precision"], "precision_ci95": [round(plo, 4), round(phi, 4)],
            "coverage": held["coverage"], "coverage_ci95": [round(clo, 4), round(chi, 4)],
            "negatives_mapped": sum(1 for w in held["wrong"] if w["label"] is None),
        },
        "confusion": confusion(held["wrong"]),
        "wrong_examples": held["wrong"][:30],
        "set_in_code": "set QUESTION_SIM_MIN and QUESTION_MARGIN_MIN in concept_cards.py to thresholds only if calibrated",
    }


def make_chat(client: GroqClient) -> ChatFn:
    async def chat(messages: list[dict[str, str]]) -> str | None:
        return await client.chat(messages, max_tokens=1200, json_mode=True, reasoning="none", temperature=0.8)

    return chat


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true", help="generate the questions with Groq (spends quota)")
    p.add_argument("--from-data", metavar="PATH", help="calibrate from an existing jsonl; no LLM calls")
    p.add_argument("--data-file", default="eval_cards/question_mapper_data.jsonl")
    p.add_argument("--report", default="eval_cards/question_mapper.json")
    p.add_argument("--max-tokens-total", type=int, default=0)
    return p.parse_args(argv)


async def main(argv: list[str] | None = None, chat: ChatFn | None = None, embedder: Any = None) -> int:
    args = _args(argv)
    concepts = sorted(card_concepts())
    if not args.write and not args.from_data:
        print(f"concepts={len(concepts)} positives={len(concepts) * PER_CONCEPT} negatives={NEGATIVES} seed={SEED} "
              f"est_tokens~{EST_TOKENS}")
        print("dry-run: no API calls (pass --write to generate, or --from-data PATH to recalibrate)")
        return 0
    budget = TokenBudget(args.max_tokens_total)
    if args.from_data:
        rows = [json.loads(ln) for ln in Path(args.from_data).read_text(encoding="utf-8").splitlines() if ln.strip()]
    else:
        try:
            rows = await generate_data(chat or make_chat(GroqClient(budget)), concepts)
        except BudgetExhausted as exc:
            print(f"stopped cleanly: {exc}")
            return 0
        path = Path(args.data_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"saved {len(rows)} questions to {path} tokens_used={budget.used}")
    if embedder is None:
        from api.services.embedding_service_v3 import EmbeddingServiceV3

        embedder = EmbeddingServiceV3()
    calib, test = split_rows(rows)
    ranked = rank_rows(calib, embedder), rank_rows(test, embedder)
    if getattr(embedder, "_fallback_mode", False):
        print("embedder is in hash-fallback mode; thresholds from it would mean nothing")
        return 2
    report = build_report(*ranked)
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("thresholds", "test")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
