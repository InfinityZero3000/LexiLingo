"""RQ6 harness: same pipeline state, same model, only `retrieved_context` differs (L2 vs concept card). Dry-run by default."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _card_common import (  # noqa: E402
    BudgetExhausted,
    GroqClient,
    TokenBudget,
    approx_tokens,
    parse_json,
    prepare_kuzu_copy,
    resolve_concepts,
)
from api.services.trace_cag.concept_cards import (  # noqa: E402
    CARD_POLICY_VERSION,
    COLLECTION,
    card_key,
    card_lang,
    pick_concept_with_source,
    render_card_context,
)

SEED = 42
LEVELS = ("A1", "A2", "B1", "B2")
BANDS = ("new", "developing", "mastered")
SENTENCES_PER_PAIR = 3
ANSWER_TOKENS = 512
BOOTSTRAP_ROUNDS = 10_000
RQ6_LOWER_BOUND = -0.05
# Not measured: one pipeline pass ~1.2k (diagnosis), two answers ~4.7k, two judge calls ~3.0k, sample writing ~0.3k.
PIPELINE_TOKENS_EST = 1200
ITEM_TOKENS_EST = 9000

# Chat(messages, kind) -> text. Kinds: "samples", "answer", "judge".
ChatFn = Callable[[list[dict[str, str]], str], Awaitable[str | None]]


def concept_label(concept_id: str) -> str:
    return concept_id.split(".", 1)[-1].replace("_", " ").replace("-", " ")


def sample_id(concept_id: str, level: str, kind: str, index: int) -> str:
    return hashlib.sha256(f"{concept_id}|{level}|{kind}|{index}".encode()).hexdigest()[:12]


def plan_pairs(concepts: list[str], levels: list[str], seed: int = SEED) -> list[dict[str, Any]]:
    """Every (concept, level) gets SENTENCES_PER_PAIR error sentences; every second concept also one question."""
    pairs = [{"concept_id": c, "level": lv, "kind": "error"} for c in concepts for lv in levels]
    rng = random.Random(seed)
    for i, c in enumerate(concepts):
        if i % 2 == 0:
            pairs.append({"concept_id": c, "level": rng.choice(levels), "kind": "question"})
    return pairs


def assign_band(index: int) -> str:
    return BANDS[index % len(BANDS)]


def planned_items(pairs: list[dict[str, Any]]) -> int:
    return sum(SENTENCES_PER_PAIR if p["kind"] == "error" else 1 for p in pairs)


def samples_prompt(pair: dict[str, Any]) -> str:
    label = concept_label(pair["concept_id"])
    if pair["kind"] == "question":
        return (
            f"Write ONE question a CEFR {pair['level']} English learner (first language Vietnamese) would ask a tutor about "
            f"'{label}'. Plain wording, no personal data. Return JSON: {{\"items\": [str]}}."
        )
    return (
        f"Write {SENTENCES_PER_PAIR} different short messages a CEFR {pair['level']} English learner (first language "
        f"Vietnamese) might type, each containing a realistic mistake about '{label}', at that level's vocabulary and "
        f"length. No personal data, no names. Return JSON: {{\"items\": [str]}}."
    )


async def make_pair_samples(pair: dict[str, Any], chat: ChatFn) -> list[str]:
    data = parse_json(await chat([{"role": "user", "content": samples_prompt(pair)}], "samples"))
    items = [str(x).strip() for x in ((data or {}).get("items") or []) if str(x).strip()]
    return items[: SENTENCES_PER_PAIR if pair["kind"] == "error" else 1]


def build_samples(pair: dict[str, Any], texts: list[str], start_index: int) -> list[dict[str, Any]]:
    return [
        {
            "id": sample_id(pair["concept_id"], pair["level"], pair["kind"], i),
            "concept_id": pair["concept_id"], "level": pair["level"], "kind": pair["kind"], "text": t,
            "band": assign_band(start_index + i),
        }
        for i, t in enumerate(texts)
    ]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


async def ensure_samples(pairs: list[dict[str, Any]], path: Path, chat: ChatFn, resume: bool) -> list[dict[str, Any]]:
    """Append-only: a stop mid-way leaves finished pairs on disk and --resume carries on after them."""
    rows = _read_jsonl(path) if resume else []
    if not resume and path.exists():
        path.unlink()
    done = {(r["concept_id"], r["level"], r["kind"]) for r in rows}
    index = len(rows)
    for pair in pairs:
        if (pair["concept_id"], pair["level"], pair["kind"]) in done:
            continue
        new = build_samples(pair, await make_pair_samples(pair, chat), index)
        _append_jsonl(path, new)
        rows += new
        index += len(new)
    return rows


def eval_states(raw_state: dict[str, Any], card: dict[str, Any], concept_id: str, band: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(off, on): the same state, differing only in `retrieved_context`."""
    internal = [t for t in (raw_state.get("retrieval_trace") or []) if not t.get("is_external")]
    context = render_card_context({**card, "concept_id": concept_id, "band": band}, internal)
    return dict(raw_state), {**raw_state, "retrieved_context": context}


def judge_prompt(sample: dict[str, Any], answer_a: str, answer_b: str) -> str:
    return (
        "Two tutors answered the same learner. Judge blind.\n"
        f"Learner level: {sample['level']}. Mastery of the concept: {sample['band']}. Concept: {concept_label(sample['concept_id'])}.\n"
        f"Learner message: {sample['text']}\n\n[A]\n{answer_a}\n\n[B]\n{answer_b}\n\n"
        "Criteria: corrects the learner's actual mistake correctly; the explanation is true; suits the level; suits the "
        'mastery band (new = from first principles, developing = common pitfalls, mastered = brief). Return JSON only: '
        '{"winner": "A"|"B"|"tie", "reason": str}.'
    )


def first_order_on_first(seed: int, sid: str) -> bool:
    return random.Random(f"{seed}:{sid}").random() < 0.5


async def judge_pair(sample: dict[str, Any], off: str, on: str, chat: ChatFn, seed: int = SEED) -> dict[str, Any]:
    """Two verdicts with the order swapped; a disagreement is a tie."""
    on_first = first_order_on_first(seed, sample["id"])
    verdicts: list[str] = []
    reasons: list[str] = []
    for flipped in (False, True):
        put_on_first = on_first != flipped
        a, b = (on, off) if put_on_first else (off, on)
        data = parse_json(await chat([{"role": "user", "content": judge_prompt(sample, a, b)}], "judge")) or {}
        w = str(data.get("winner") or "tie").strip().upper()
        reasons.append(str(data.get("reason") or "")[:300])
        if w == "A":
            verdicts.append("on" if put_on_first else "off")
        elif w == "B":
            verdicts.append("off" if put_on_first else "on")
        else:
            verdicts.append("tie")
    outcome = verdicts[0] if verdicts[0] == verdicts[1] else "tie"
    return {"outcome": outcome, "verdicts": verdicts, "on_first_in_pass1": on_first, "reasons": reasons}


def paired_bootstrap_ci(diffs: list[float], rounds: int = BOOTSTRAP_ROUNDS, seed: int = SEED) -> tuple[float, float, float]:
    """(mean, lo, hi): 95% percentile interval of the mean of paired differences."""
    n = len(diffs)
    if n == 0:
        return 0.0, 0.0, 0.0
    rng = random.Random(seed)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(rounds))
    return sum(diffs) / n, means[int(0.025 * rounds)], means[min(rounds - 1, int(0.975 * rounds))]


def _tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    wins = sum(r["outcome"] == "on" for r in rows)
    losses = sum(r["outcome"] == "off" for r in rows)
    n = len(rows)
    return {"n": n, "win": wins, "loss": losses, "tie": n - wins - losses,
            "win_rate_diff": round((wins - losses) / n, 4) if n else None}


def build_report(results: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    done = [r for r in results if r.get("status") == "done"]
    skipped = defaultdict(int)
    for r in results:
        if r.get("status") != "done":
            skipped[r.get("reason") or "unknown"] += 1
    diffs = [1.0 if r["outcome"] == "on" else -1.0 if r["outcome"] == "off" else 0.0 for r in done]
    mean, lo, hi = paired_bootstrap_ci(diffs)
    off_tok = [r["prompt_tokens_off"] for r in done]
    on_tok = [r["prompt_tokens_on"] for r in done]
    by = lambda key: {k: _tally([r for r in done if r[key] == k]) for k in sorted({r[key] for r in done})}  # noqa: E731
    return {
        **meta,
        "data_source": "synthetic_samples",
        "judge_note": "judge is the same model family as the answerer; order randomised and swapped, disagreement = tie",
        "n_evaluated": len(done),
        "skipped": dict(skipped),
        **_tally(done),
        "win_rate_diff_ci95": [round(lo, 4), round(hi, 4)],
        "bootstrap": {"rounds": BOOTSTRAP_ROUNDS, "seed": SEED, "paired": True},
        "rq6_threshold": RQ6_LOWER_BOUND,
        "rq6_pass": bool(done) and lo > RQ6_LOWER_BOUND,
        "prompt_tokens_mean_off": round(sum(off_tok) / len(off_tok), 1) if off_tok else None,
        "prompt_tokens_mean_on": round(sum(on_tok) / len(on_tok), 1) if on_tok else None,
        "by_level": by("level"),
        "by_band": by("band"),
        "by_card_source": by("concept_source"),
        "mean_diff": round(mean, 4),
    }


async def evaluate_sample(
    sample: dict[str, Any],
    *,
    pipeline: Any,
    kg_version: str,
    fetch_card: Callable[[str], Awaitable[dict[str, Any] | None]],
    chat: ChatFn,
    usage: Callable[[], dict[str, int]],
    seed: int = SEED,
) -> dict[str, Any]:
    from api.services.trace_cag.generate import build_generation_prompt

    base = {"id": sample["id"], "level": sample["level"], "band": sample["band"], "kind": sample["kind"]}
    raw = await pipeline.analyze(
        user_input=sample["text"],
        session_id=f"eval-{sample['id']}",
        learner_profile={"level": sample["level"], "native_language": "Vietnamese"},
        cache_policy="off",
        generation_policy="skip",
        return_raw_state=True,
    )
    concept_id, source = pick_concept_with_source(raw)
    if not concept_id:
        return {**base, "status": "skipped", "reason": "no_concept"}
    card = await fetch_card(card_key(concept_id, sample["level"], card_lang("Vietnamese"), sample["band"], kg_version, CARD_POLICY_VERSION))
    if not card:
        return {**base, "status": "skipped", "reason": "no_card", "concept_id": concept_id}
    off_state, on_state = eval_states(raw, card, concept_id, sample["band"])
    answers: dict[str, str] = {}
    tokens: dict[str, int] = {}
    for arm, state in (("off", off_state), ("on", on_state)):
        _, messages = build_generation_prompt(state)
        answers[arm] = (await chat(messages, "answer")) or ""
        tokens[arm] = usage().get("prompt_tokens") or approx_tokens("".join(m["content"] for m in messages))
    if not (answers["off"] and answers["on"]):
        return {**base, "status": "skipped", "reason": "empty_answer", "concept_id": concept_id}
    verdict = await judge_pair(sample, answers["off"], answers["on"], chat, seed)
    return {**base, "status": "done", "concept_id": concept_id, "concept_source": source, "card_key": card["_id"],
            "prompt_tokens_off": tokens["off"], "prompt_tokens_on": tokens["on"], **verdict}


def make_chat(client: GroqClient) -> ChatFn:
    async def chat(messages: list[dict[str, str]], kind: str) -> str | None:
        if kind == "samples":
            return await client.chat(messages, max_tokens=400, json_mode=True, reasoning="none", temperature=0.8)
        if kind == "judge":
            return await client.chat(messages, max_tokens=200, json_mode=True, reasoning="none", temperature=0.0)
        return await client.chat(messages, max_tokens=ANSWER_TOKENS, reasoning="none", temperature=0.3)

    return chat


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--concepts", default="closed")
    p.add_argument("--levels", default=",".join(LEVELS))
    p.add_argument("--samples-file", default="eval_cards/samples.jsonl")
    p.add_argument("--checkpoint", default="eval_cards/results.jsonl")
    p.add_argument("--report", default="eval_cards/report.json")
    p.add_argument("--card-status", default="approved", choices=["approved", "verified"],
                   help="verified lets you trial before the review; the RQ6 number must use approved")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--limit", type=int, default=0, help="evaluate at most N samples this run")
    p.add_argument("--write", action="store_true", help="call the LLM and the pipeline (spends quota)")
    p.add_argument("--max-tokens-total", type=int, default=0)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--kuzu-copy", action="store_true")
    p.add_argument("--report-only", action="store_true", help="rebuild the report from the checkpoint, no calls")
    return p.parse_args(argv)


async def main(
    argv: list[str] | None = None,
    chat: ChatFn | None = None,
    pipeline: Any = None,
    fetch_card: Callable[[str], Awaitable[dict[str, Any] | None]] | None = None,
) -> int:
    args = _args(argv)
    ckpt, samples_path, report_path = Path(args.checkpoint), Path(args.samples_file), Path(args.report)
    if args.report_only:
        report = build_report(_read_jsonl(ckpt), {"mode": "report-only"})
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    concepts = resolve_concepts(args.concepts)
    levels = [x.strip().upper() for x in args.levels.split(",") if x.strip()]
    pairs = plan_pairs(concepts, levels, args.seed)
    n_items = planned_items(pairs)
    print(f"concepts={len(concepts)} levels={len(levels)} pairs={len(pairs)} samples={n_items} "
          f"est_tokens~{n_items * ITEM_TOKENS_EST} (~{ITEM_TOKENS_EST} per item) seed={args.seed}")
    if not args.write:
        print("dry-run: no API calls, nothing stored (pass --write to run)")
        return 0

    budget = TokenBudget(args.max_tokens_total)
    client = GroqClient(budget)
    call = chat or make_chat(client)
    tmp = None
    from api.core.database import mongodb_manager

    try:
        if args.kuzu_copy:
            tmp, copy_path = prepare_kuzu_copy()
            print(f"kuzu copy: {copy_path}")
        from api.services.kg_service_v3 import get_kg_service

        kg_version = get_kg_service().get_kg_content_version()
        print(f"kg_version={kg_version} policy={CARD_POLICY_VERSION}")
        await mongodb_manager.connect()
        if pipeline is None:
            from api.services.trace_cag.graph import get_trace_cag

            pipeline = await get_trace_cag()

        async def default_fetch(key: str) -> dict[str, Any] | None:
            doc = await mongodb_manager.db[COLLECTION].find_one({"_id": key})
            return doc if doc and doc.get("status") == args.card_status else None

        fetch = fetch_card or default_fetch
        stopped = None
        try:
            samples = await ensure_samples(pairs, samples_path, call, args.resume)
            done_ids = {r["id"] for r in _read_jsonl(ckpt)} if args.resume else set()
            if not args.resume and ckpt.exists():
                ckpt.unlink()
            todo = [s for s in samples if s["id"] not in done_ids]
            if args.limit:
                todo = todo[: args.limit]
            for s in todo:
                row = await evaluate_sample(s, pipeline=pipeline, kg_version=kg_version, fetch_card=fetch,
                                            chat=call, usage=lambda: client.last_usage, seed=args.seed)
                budget.add(PIPELINE_TOKENS_EST)
                _append_jsonl(ckpt, [row])
        except BudgetExhausted as exc:
            stopped = str(exc)
            print(f"stopped cleanly: {stopped}")
    finally:
        await mongodb_manager.disconnect()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    report = build_report(_read_jsonl(ckpt), {"kg_version": kg_version, "card_status": args.card_status,
                                              "stopped": stopped, "tokens_used": budget.used, "seed": args.seed})
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("n_evaluated", "win", "loss", "tie", "win_rate_diff", "win_rate_diff_ci95", "rq6_pass", "skipped", "tokens_used")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
