"""R5 pre-registration: controlled learner overlay off/read ablation; offline dry-run by default."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from _card_common import (BudgetExhausted, GroqClient, TokenBudget, approx_tokens,
                          parse_json, prepare_kuzu_copy, resolve_concepts)
from eval_concept_cards import judge_pair, paired_bootstrap_ci

MODEL = "qwen/qwen3.8-27b"
SEED = 42
MIN_N = 30  # Registered before any generation: default cohort has 120 paired turns.
THRESHOLD = -0.05
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CAVEAT = ("The judge shares a model family with the answerer; this is a regression guard, "
          "not proof of better teaching. Synthetic learners and fixed KG candidates limit generalisation.")

# Hand-authored utterances, never LLM-generated; each error targets its named concept.
ERRORS = {
    "subject_verb_agreement": "They goes to school.",
    "third_person_s": "She go to school.",
    "past_simple": "Did you went to school?",
    "past_time_markers": "Yesterday I go to school.",
    "present_perfect": "I have went to school.",
    "comparatives": "This book is more better.",
    "superlatives": "This is the most best book.",
    "articles_a_an": "I have a apple.",
    "adverbs_frequency": "Always I study English.",
    "modal_can_could": "I can to swim.",
    "modal_must_should": "You should must study.",
    "present_continuous": "She is eat now.",
    "gerund_infinitive": "I enjoy to swim.",
    "conditionals_first": "If it will rain, I will stay home.",
    "conditionals_second": "If I would be rich, I would travel.",
    "conditionals_third": "If I had studied, I would pass last week's test.",
    "reported_speech": "He said that he is tired the day before.",
    "passive_voice": "The book was write by her.",
    "relative_clauses": "The person which helped me is kind.",
    "prepositions_time": "I study English in Monday.",
    "article_omission": "I bought book and read it.",
    "article_the_specific": "I bought a book. A book I bought is blue.",
    "preposition_confusion": "I am interested on music.",
    "tense_confusion": "Last week I go to school.",
    "missing_auxiliary": "Where you live?",
    "missing_copula": "She very happy.",
    "plural_nouns": "I have two book.",
    "possessive_s": "This is my sister book.",
    "object_pronoun": "Please help I.",
    "subject_pronoun_drop": "Is very cold here.",
    "word_order": "I like very much this book.",
    "wrong_word_form": "She sings beautiful.",
    "conjunctions": "Although it rained, but we went out.",
    "phrasal_verbs_common": "Please turn off it.",
}

CORRECTIONS = {
    "subject_verb_agreement": "They go to school.",
    "articles_a_an": "I have an apple.",
    "past_simple": "Did you go to school?",
    "gerund_infinitive": "I enjoy swimming.",
    "passive_voice": "The book was written by her.",
    "comparatives": "This book is better.",
    "article_omission": "I bought a book and read it.",
    "article_the_specific": "I bought a book. The book I bought is blue.",
    "preposition_confusion": "I am interested in music.",
    "tense_confusion": "Last week I went to school.",
    "missing_auxiliary": "Where do you live?",
    "missing_copula": "She is very happy.",
    "plural_nouns": "I have two books.",
    "possessive_s": "This is my sister's book.",
    "object_pronoun": "Please help me.",
    "subject_pronoun_drop": "It is very cold here.",
    "word_order": "I like this book very much.",
    "wrong_word_form": "She sings beautifully.",
    "conjunctions": "Although it rained, we went out.",
    "phrasal_verbs_common": "Please turn it off.",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def make_samples(concepts, n=40, turns=3, seed=SEED):
    """Sparse maps: two weak, two mastered, all remaining concepts unseen. Fixed clock."""
    if len(concepts) < 5 or n < 1 or turns < 1:
        raise ValueError("Need >=5 concepts and positive learner/turn counts")
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        chosen = rng.sample(sorted(concepts), 5)
        level = rng.choice(("A1", "A2", "B1", "B2"))
        states = {}
        for j, cid in enumerate(chosen[:4]):
            states[cid] = {"concept_id": cid, "mastery_probability": round(rng.uniform(
                0.1 if j < 2 else 0.8, 0.35 if j < 2 else 0.95), 4),
                "error_count": rng.randint(2, 6) if j < 2 else 0,
                "stability_days": 1.0 if j < 2 else 60.0,
                "last_interacted_at": "2026-11-30T00:00:00+00:00"}
            # Mastery comes from graded practice only, so a weak concept carries its attempts.
            states[cid]["attempt_count"] = states[cid]["error_count"] + (1 if j < 2 else 6)
        for t in range(turns):
            # Weak / mastered / unseen target, repeated for longer cohorts.
            cid = chosen[(0, 2, 4)[t % 3]]
            label = cid.split(".", 1)[-1].replace("_", " ")
            example = ERRORS.get(cid.split(".", 1)[-1]) if t % 3 == 0 else None
            text = (f'Please help with this sentence: "{example}"' if example else
                    f"Can you show me a short example of {label} and let me practise?")
            rows.append({"id": f"learner-{i:03d}-turn-{t:02d}", "learner_id": f"synthetic-{i:03d}",
                         "level": level, "concept_id": cid, "text": text, "has_error": bool(example),
                         "candidate_ids": chosen, "learner_concept_states": deepcopy(states)})
    return rows


def load_catalog():
    """Use actual checked-in KG nodes; do not invent grounding or open live stores."""
    nodes = {}
    for file in sorted((ROOT / "data/kg").glob("*.json")):
        data = json.loads(file.read_text())
        if isinstance(data, dict):
            nodes.update({x["id"]: x for x in data.get("concepts", []) if x.get("id")})
    return nodes


def base_state(sample, catalog):
    key = sample["concept_id"].split(".", 1)[-1]
    errors = ([{"span": ERRORS[key], "correction": CORRECTIONS[key], "type": key,
                "explanation": "Use the corrected form in this sentence."}]
              if sample["has_error"] else [])
    return {"user_input": sample["text"], "user_id": sample["learner_id"],
            "session_id": sample["id"], "learner_profile": {"level": sample["level"],
            "native_language": "Vietnamese"}, "conversation_history": [], "cache_policy": "off",
            "generation_policy": "skip", "learner_concept_states": {},
            "diagnosis_intent": "correct" if sample["has_error"] else "ask",
            "diagnosis_root_causes": [sample["concept_id"]] if sample["has_error"] else [],
            "diagnosis_errors": errors, "diagnosis_confidence": 1.0,
            "kg_seed_concepts": sample["candidate_ids"],
            "kg_expanded_nodes": [{**catalog[c], "depth": 1} for c in sample["candidate_ids"]]}


async def retrieve_arms(sample, catalog):
    """Real overlay loader + retrieval + prompt; all upstream evidence held fixed.

    No cache, card, external retrieval, dense stage, backend, or dependency publishing.
    This is a controlled replay, not a full end-to-end production benchmark.
    """
    from api.core.config import settings
    from api.clients import learner_state_client as client
    from api.services.trace_cag import nodes_v2, retrieve
    from api.services.trace_cag.generate import build_generation_prompt
    from api.services.trace_cag.cache_utils import struggling_concept

    async def synthetic_read(user_id, concept_ids):
        if user_id != sample["learner_id"]:
            raise AssertionError("Unexpected learner")
        return client.LearnerStateResult(states={c: deepcopy(v) for c, v in
            sample["learner_concept_states"].items() if c in concept_ids})

    async def no_publish(*args, **kwargs):
        return None

    async def no_external(*args, **kwargs):
        return []

    class EmptyDocuments:
        query_l2 = staticmethod(no_external)

    class FrozenClock:
        @staticmethod
        def now(tz=None):
            return NOW

    raw = base_state(sample, catalog)
    arms = {}
    with ExitStack() as stack:
        for name, value in {"KG_ENABLED": False, "TRACECAG_CONCEPT_CARD_MODE": "off"}.items():
            stack.enter_context(patch.object(settings, name, value))
        stack.enter_context(patch.object(client, "read_learner_state", autospec=True, side_effect=synthetic_read))
        stack.enter_context(patch.object(retrieve, "publish_dependency_version", autospec=True, side_effect=no_publish))
        stack.enter_context(patch.object(retrieve, "get_doc_intel_service", autospec=True, return_value=EmptyDocuments()))
        stack.enter_context(patch.object(retrieve, "datetime", FrozenClock))
        stack.enter_context(patch.object(retrieve.logger, "disabled", True))
        stack.enter_context(patch.dict(os.environ, {"TRACECAG_USE_LEARNED_RANKER": "false",
            "KG_CONTEXT_V2": "true", "TRACECAG_RETRIEVE_BUDGET_KG_MS": "10000",
            "TRACECAG_RETRIEVE_BUDGET_VECTOR_MS": "10000",
            "TRACECAG_RETRIEVE_BUDGET_FUSION_MS": "10000"}))
        for arm in ("off", "read"):
            with patch.object(settings, "LEARNER_STATE_MODE", arm):
                state = deepcopy(raw)
                state.update(await nodes_v2._load_learner_concept_overlay(state, state))
                state.update(await retrieve.retrieve_node(state))
                _, messages = build_generation_prompt(state)
                arms[arm] = {"retrieved_context_hash": digest(state["retrieved_context"]),
                             "evidence_order": [r["item_id"] for r in state["retrieval_trace"]],
                             "evidence_order_changed": bool(state.get("overlay_reordered")),
                             "struggling_hint_present": bool(struggling_concept(
                                 state["learner_concept_states"], state.get("learner_chat_errors") or {},
                                 state["diagnosis_root_causes"], NOW)),
                             "messages": messages, "reply": None}
    changed = arms["off"]["evidence_order"] != arms["read"]["evidence_order"]
    for arm in arms.values():
        arm["evidence_order_changed"] = changed
    return arms


def judge_prompt(sample, answer_a, answer_b):
    # Both replies share the same hidden learner ground truth. Never include experimental labels.
    ground_truth = {c: {k: v[k] for k in ("mastery_probability", "error_count")}
                    for c, v in sample["learner_concept_states"].items()}
    return ("Two tutors answered the same learner. Judge blind.\n"
            f"CEFR: {sample['level']}. Known learning history: {json.dumps(ground_truth)}. "
            "Unlisted concepts are unseen.\n"
            f"Learner message: {sample['text']}\n[A]\n{answer_a}\n[B]\n{answer_b}\n"
            "Criteria: addresses the learner's actual weakness; level-appropriate; factually correct; "
            "does not lecture on mastered material. Prioritise correctness over personalisation. "
            'Return JSON only: {"winner": "A"|"B"|"tie", "reason": str}.')


def make_chat(client, seed):
    async def chat(messages, kind):
        output_limit = 200 if kind == "judge" else 512
        # A byte per token is a conservative BPE upper bound, plus framing overhead.
        # The printed cost estimate uses chars/4; that estimate is NOT the spending guard.
        estimate = sum(len(m["content"].encode("utf-8")) + 64 for m in messages) + output_limit + 256
        if client.budget.limit and client.budget.used + estimate > client.budget.limit:
            raise BudgetExhausted("insufficient remaining token budget for next request")
        text = await client.chat(messages, max_tokens=output_limit, json_mode=kind == "judge",
                                 reasoning="none", temperature=0.0, seed=seed)
        if not text:
            raise BudgetExhausted("empty response; pair remains resumable")
        if kind == "judge" and (parse_json(text) or {}).get("winner") not in {"A", "B", "tie"}:
            raise BudgetExhausted("invalid judge response; pair remains resumable")
        return text
    return chat


def build_report(rows, meta, stopped=None, dry_run=False):
    judged = [r for r in rows if r.get("status") == "done"]
    diffs = [1.0 if r["outcome"] == "on" else -1.0 if r["outcome"] == "off" else 0.0 for r in judged]
    mean, lo, hi = paired_bootstrap_ci(diffs, rounds=10_000, seed=SEED)
    complete = not stopped and len(judged) >= MIN_N and len(judged) == len(rows) and not dry_run
    passed = complete and lo > THRESHOLD
    changed = sum(r["arms"]["off"]["retrieved_context_hash"] !=
                  r["arms"]["read"]["retrieved_context_hash"] for r in rows)
    # A reordering of the same passages is a weaker intervention than a different set reaching the prompt.
    set_changed = sum(set(r["arms"]["off"]["evidence_order"]) != set(r["arms"]["read"]["evidence_order"])
                      for r in rows)
    prompt_changed = sum(r["arms"]["off"]["messages"] != r["arms"]["read"]["messages"] for r in rows)
    return {**meta, "data_source": "synthetic", "n": len(judged), "n_turns": len(rows),
            "model": MODEL, "seeds": {"samples": meta["seed"], "generation": meta["seed"],
            "judge_order": meta["seed"], "bootstrap": SEED}, "bootstrap_resamples": 10_000,
            "ci95": [lo, hi] if judged else None, "win_rate_read_minus_off": mean if judged else None,
            "wins_read": diffs.count(1.0), "wins_off": diffs.count(-1.0), "ties": diffs.count(0.0),
            "min_judged_pairs": MIN_N, "threshold": THRESHOLD, "pass": passed if complete else None,
            "result": "pass" if passed else "fail" if complete else "inconclusive",
            "stopped": stopped, "contexts_differ": changed,
            "contexts_differ_share": changed / len(rows) if rows else 0.0,
            "evidence_set_differs": set_changed,
            "evidence_order_only": changed - set_changed,
            "prompts_differ": prompt_changed,
            "overlay_note": ("Overlay changed nothing; a tie is not evidence." if not prompt_changed else
                             "Contexts unchanged; hints alone may differ. Context ties are not evidence of retrieval benefit."
                             if not changed else "Context changes measure exposure, not teaching benefit."),
            "caveat": CAVEAT, "dry_run": dry_run,
            "protocol": "r5-v1: fixed KG candidates, synthetic diagnosis roots; cards/dense/external/cache off; no prerequisites",
            "clock": NOW.isoformat()}


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def save_rows(path, rows):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    temporary.replace(path)


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learners", type=int, default=40)
    parser.add_argument("--turns-per-learner", type=int, default=3)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--output", type=Path, default=Path("scripts/eval_learner_overlay/results.jsonl"))
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-tokens-total", type=int, default=200_000)
    parser.add_argument("--kuzu-copy", action="store_true")
    parser.add_argument("--kuzu-source", help="Optional source for --kuzu-copy; only the disposable copy is opened")
    args = parser.parse_args(argv)
    if args.max_tokens_total <= 0:
        parser.error("--max-tokens-total must be positive")
    return args


async def main(argv=None):
    args = arguments(argv)
    # Pin the same model for all GroqClient calls without changing config files.
    with patch.dict(os.environ, {"GROQ_MODEL": MODEL}):
        return await run(args)


async def run(args):
    from api.core.config import settings
    closed = resolve_concepts("closed")
    catalog = load_catalog()
    temporary = None
    original_kg_path = settings.KUZU_DB_PATH
    original_kg_env = os.environ.get("KUZU_DB_PATH")
    try:
        if args.kuzu_copy:
            temporary, copy = prepare_kuzu_copy(args.kuzu_source)
            import kuzu
            db = kuzu.Database(copy, read_only=True)
            conn = kuzu.Connection(db)
            try:
                result = conn.execute("MATCH (c:Concept) RETURN c.id, c.title, c.keywords, c.level")
                catalog = {}
                while result.has_next():
                    cid, title, keywords, level = result.get_next()
                    catalog[cid] = dict(id=cid, title=title, keywords=keywords, level=level)
            finally:
                conn.close()
                db.close()
        concepts = [c for c in closed if c in catalog]
        missing = sorted(set(closed) - set(concepts))
        if missing:
            print(f"Closed ids absent from this KG (excluded, never fabricated): {missing}")
        samples = make_samples(concepts, args.learners, args.turns_per_learner, args.seed)
        meta = {"seed": args.seed, "learners": args.learners, "turns_per_learner": args.turns_per_learner,
                "catalog_hash": digest(catalog), "samples_hash": digest(samples), "protocol_version": "r5-v1",
                "code_hash": digest({name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                    for name in ("scripts/eval_learner_overlay_ablation.py", "scripts/_card_common.py",
                                 "scripts/eval_concept_cards.py", "api/services/trace_cag/retrieve.py",
                                 "api/services/trace_cag/generate.py", "api/services/trace_cag/nodes_v2.py",
                                 "api/services/learner_overlay.py")}),
                "concepts": concepts, "excluded_missing_concepts": missing}
        path = args.output
        path.parent.mkdir(parents=True, exist_ok=True)
        meta_path = path.with_suffix(".meta.json")
        if path.exists():
            if not args.resume:
                raise ValueError("Output exists; use --resume or a different --output")
            if not meta_path.exists() or json.loads(meta_path.read_text()) != meta:
                raise ValueError("Resume protocol, seed, cohort or KG catalog changed")
            rows = read_rows(path)
            if [r["sample"] for r in rows] != samples:
                raise ValueError("Resume samples differ from the registered cohort")
        else:
            rows = [{"id": s["id"], "sample": s, "status": "planned"} for s in samples]
            meta_path.write_text(json.dumps(meta, indent=2))
            save_rows(path, rows)
        # Retrieval for every pair precedes paid calls; preserve prompts and partial answers on every call.
        for row in rows:
            if "arms" not in row:
                row["arms"] = await retrieve_arms(row["sample"], catalog)
                row["status"] = "retrieved"
        save_rows(path, rows)
        budget = TokenBudget(args.max_tokens_total)
        stopped = None
        if args.run:
            chat = make_chat(GroqClient(budget), args.seed)
            try:
                for row in rows:
                    if row["status"] == "done":
                        continue
                    for arm in ("off", "read"):
                        if not row["arms"][arm]["reply"]:
                            row["arms"][arm]["reply"] = await chat(row["arms"][arm]["messages"], "answer")
                            save_rows(path, rows)
                    verdict = await judge_pair(row["sample"], row["arms"]["off"]["reply"],
                        row["arms"]["read"]["reply"], chat, args.seed, prompt_builder=judge_prompt)
                    row.update(verdict, status="done")
                    save_rows(path, rows)
            except BudgetExhausted as exc:
                stopped = str(exc)
                save_rows(path, rows)
        estimate = sum(sum(approx_tokens(m["content"]) + 16 for m in a["messages"]) + 512
                       for r in rows for a in r["arms"].values())
        estimate += sum(2 * (approx_tokens(judge_prompt(r["sample"], "x" * 2048, "y" * 2048)) + 216)
                        for r in rows)
        report = build_report(rows, {**meta, "tokens_used_this_invocation": budget.used,
                                    "max_tokens_total": args.max_tokens_total, "estimated_tokens": estimate},
                              stopped=stopped, dry_run=not args.run)
        report_path = path.with_suffix(".report.json")
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
        print("mode     | n judged/turns | contexts differ | estimated tokens | result")
        print(f"{'run' if args.run else 'dry-run':8} | {report['n']}/{len(rows)} | "
              f"{report['contexts_differ']}/{len(rows)} ({report['contexts_differ_share']:.1%}) | "
              f"{estimate} | {report['result']}")
        print(f"data_source=synthetic model={MODEL} seed={args.seed} bootstrap_seed=42 "
              f"CI95={report['ci95']} pass={report['pass']} (lower bound > -0.05; min_n={MIN_N})")
        print(f"evidence set differs {report['evidence_set_differs']}/{len(rows)}; "
              f"reordered only {report['evidence_order_only']}/{len(rows)}")
        print(report["overlay_note"])
        print(CAVEAT)
        print(f"report={report_path}; tokens_used={budget.used}; stopped={stopped}")
        return 0 if report["pass"] else 1 if report["pass"] is False else 2
    finally:
        settings.KUZU_DB_PATH = original_kg_path
        if original_kg_env is None:
            os.environ.pop("KUZU_DB_PATH", None)
        else:
            os.environ["KUZU_DB_PATH"] = original_kg_env
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
