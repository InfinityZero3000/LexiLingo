"""Offline builder for shared concept cards. Dry-run by default; --write is the only path that calls an LLM."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from api.services.trace_cag.concept_cards import (  # noqa: E402
    CARD_POLICY_VERSION,
    COLLECTION,
    STATUSES,
    card_dependencies,
    card_key,
)
from _card_common import (  # noqa: E402
    BudgetExhausted,
    GroqClient,
    TokenBudget,
    parse_json,
    prepare_kuzu_copy,
    resolve_concepts,
)

LlmFn = Callable[[list[dict[str, str]], str], Awaitable[str | None]]

GEN_TOKENS = 900
BLIND_TOKENS = 250
RUBRIC_TOKENS = 400
MAX_ATTEMPTS = 3
BLOCKING = ("factual", "quiz", "personal_data", "band")
CRITERIA = (*BLOCKING, "level")
# Not measured. One attempt: generation ~1.9k + blind ~0.3k + rubric ~1.2k = ~3.4k; the prod run of 93 cards
# verified 19% on the first try, so repair adds roughly 60% more attempts on average.
PER_ATTEMPT_TOKENS = 3400
PER_CARD_TOKENS = 5500
BANDS = ("new", "developing", "mastered")
LEVELS = "A1,A2,B1,B2"
VI_NOTE_LEVELS = {"A1", "A2"}
BAND_BRIEF = {
    "new": "Explain from scratch with ONE simple rule and one or two plain examples.",
    "developing": "Focus on the typical mistakes learners make and show how to fix each one.",
    "mastered": "Give a one-line reminder, then 2-3 exceptions or edge cases ONLY. Do not restate the basic rule.",
}
LEVEL_BRIEF = {
    "A1": "Use only very common words; every sentence at most 12 words. Gloss any grammar term in vi_note.",
    "A2": "Use simple everyday words; every sentence at most 12 words. Gloss any grammar term in vi_note.",
    "B1": "Use clear everyday English; one new idea per sentence.",
    "B2": "Natural English is fine; precision about exceptions matters.",
}


def plan(concepts: list[str], levels: list[str], bands: list[str], lang: str, kg_version: str) -> list[dict[str, str]]:
    return [
        {
            "concept_id": c, "level": lv, "band": b, "lang": lang,
            "key": card_key(c, lv, lang, b, kg_version, CARD_POLICY_VERSION),
        }
        for c in concepts for lv in levels for b in bands
    ]


def estimate_tokens(specs: list[dict[str, str]]) -> int:
    return len(specs) * PER_CARD_TOKENS


def _evidence_for(kg: Any, concept_id: str, level: str) -> list[dict[str, str]]:
    own = (kg.get_concepts() or {}).get(concept_id) or {}
    items = [{"id": concept_id, "text": f"{own.get('title', concept_id)}: {own.get('keywords', '')}".strip(": ")}]
    return items


async def _expand(kg: Any, concept_id: str, level: str) -> list[dict[str, str]]:
    items = _evidence_for(kg, concept_id, level)
    hits = await kg.expand_best_first([concept_id], level, 1, 6)
    for node in hits.expanded_nodes:
        props = node.properties or {}
        items.append({"id": node.id, "text": f"{props.get('title', node.id)}: {props.get('keywords', '')}".strip(": ")})
    return items


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", str(text).lower()).strip()


def _blind_match(reply: str | None, answer: str) -> bool:
    return bool(reply) and bool(_norm(answer)) and _norm(answer) in _norm(reply)


def _rubric_prompt(doc: dict[str, Any]) -> str:
    card = {k: doc.get(k) for k in ("body", "vi_note", "rule", "examples", "common_errors", "quiz")}
    return (
        f"You review a study card for the concept '{doc['concept_id']}' written for a CEFR {doc['level']} learner "
        f"whose first language is Vietnamese, in mastery band '{doc['band']}' ({BAND_BRIEF[doc['band']]}).\n"
        "Decide each criterion ONCE. Do not deliberate or correct yourself: the issue text is at most one sentence "
        "and only when ok is false.\n"
        "- factual: nothing stated is false for standard English. A rule written as absolute (always/never) is false "
        "if it has an exception.\n"
        "- quiz: the quiz question has one clear short correct answer and the stated answer is correct.\n"
        "- personal_data: no personal data (real names, emails, phone numbers).\n"
        f"- band: the content fits the band's brief. {BAND_BRIEF[doc['band']]}\n"
        "- level: the wording fits the level. Standard grammar terms (noun, verb, countable, vowel/consonant sound, "
        "past simple, article...) are ALLOWED at B1 and B2, and at A1/A2 when vi_note glosses them. Fail only for "
        "dense metalanguage or very long sentences at A1/A2.\n"
        f"Card: {json.dumps(card, ensure_ascii=False)}\n"
        'Return JSON only: {"criteria": {"factual": {"ok": bool, "issue": str}, "quiz": {...}, "band": {...}, '
        '"level": {...}, "personal_data": {...}}}.'
    )


def judge_verdict(verdict: dict[str, Any] | None, level: str) -> tuple[bool, dict[str, bool], list[str]]:
    """(passes, ok-by-criterion, issues of the blocking failures). `level` blocks only at A1/A2."""
    criteria = (verdict or {}).get("criteria")
    if not isinstance(criteria, dict):
        return False, {}, ["judge returned no criteria"]
    blocking = BLOCKING + (("level",) if level.upper() in VI_NOTE_LEVELS else ())
    oks: dict[str, bool] = {}
    issues: list[str] = []
    for name in CRITERIA:
        entry = criteria.get(name)
        ok = isinstance(entry, dict) and entry.get("ok") is True
        oks[name] = ok
        if not ok and name in blocking:
            note = str(entry.get("issue") or "")[:200] if isinstance(entry, dict) else "missing"
            issues.append(f"{name}: {note}".strip())
    return not issues, oks, issues


def _generation_prompt(spec: dict[str, str], evidence: list[dict[str, str]], wants_vi: bool, feedback: list[str]) -> str:
    prompt = (
        f"Write a study card for the grammar/vocabulary concept '{spec['concept_id']}' for a CEFR {spec['level']} learner "
        f"whose first language is {'Vietnamese' if spec['lang'] == 'vi' else 'not specified'}. "
        f"{LEVEL_BRIEF.get(spec['level'].upper(), '')} {BAND_BRIEF[spec['band']]} "
        'Do not use absolute words ("always", "never") unless the rule truly has no exception. '
        "Write body and rule in English; examples stay in English. "
        + ("Add vi_note: 1-2 Vietnamese sentences on where Vietnamese speakers go wrong. " if wants_vi else "Leave vi_note empty. ")
        + "Use ONLY this evidence:\n"
        + "\n".join(f"- [{e['id']}] {e['text']}" for e in evidence)
        + '\nReturn strict JSON only, no prose: {"body": str, "vi_note": str, "rule": str, "examples": [{"text": str, '
        '"evidence_id": str}], "common_errors": [str], "quiz": {"q": str, "answer": str}}. '
        "Every example must cite an evidence_id from the list. The quiz has one short unambiguous answer."
    )
    if feedback:
        prompt += "\nYour previous card was rejected. Fix these problems: " + " | ".join(feedback)
    return prompt


async def _attempt(
    spec: dict[str, str], evidence: list[dict[str, str]], llm: LlmFn, kg_version: str, feedback: list[str]
) -> tuple[dict[str, Any], list[str]]:
    """One generation plus the three gates. Returns the doc and, when rejected, feedback for the next try."""
    ids = {e["id"] for e in evidence}
    wants_vi = spec["lang"] == "vi" and spec["level"].upper() in VI_NOTE_LEVELS
    messages = [{"role": "user", "content": _generation_prompt(spec, evidence, wants_vi, feedback)}]
    data = parse_json(await llm(messages, "gen"))
    if data is None:
        data = parse_json(await llm([*messages, {"role": "user", "content": "Return valid JSON only."}], "gen"))
    quiz = (data or {}).get("quiz") or {}
    examples = (data or {}).get("examples") or []
    cited = [str(x.get("evidence_id")) for x in examples if isinstance(x, dict)]
    supported = bool(data) and bool(examples) and all(c in ids for c in cited)
    errors = (data or {}).get("common_errors")
    doc: dict[str, Any] = {
        "_id": spec["key"],
        "concept_id": spec["concept_id"], "level": spec["level"], "lang": spec["lang"], "band": spec["band"],
        "kg_version": kg_version, "policy_version": CARD_POLICY_VERSION,
        "dependencies": card_dependencies(kg_version),
        "body": str((data or {}).get("body") or ""),
        "vi_note": str((data or {}).get("vi_note") or "") if wants_vi else "",
        "rule": str((data or {}).get("rule") or ""),
        "examples": examples if supported else [],
        "common_errors": [str(x) for x in errors][:5] if isinstance(errors, list) else [],
        "quiz": {"q": str(quiz.get("q") or ""), "answer": str(quiz.get("answer") or "")},
        "evidence_ids": sorted(set(cited) & ids),
        "source_hash": card_key("|".join(sorted(f"{e['id']}={e['text']}" for e in evidence)), "", "", "", "", ""),
        "status": "rejected",
        "quality": {
            "blind_match": False, "evidence_supported": supported, "rubric_pass": None, "rubric_issues": [],
            "rubric_criteria": {}, "reject_reason": None, "reviewer": None, "reviewed_at": None,
        },
        "created_at": datetime.now(UTC),
    }
    q = doc["quality"]
    if not (supported and doc["body"] and doc["quiz"]["q"] and doc["quiz"]["answer"]):
        if data and not supported:
            q["reject_reason"] = "evidence"
            return doc, ["Every example must cite an evidence_id taken from the evidence list."]
        q["reject_reason"] = "unparseable_or_incomplete"
        return doc, ["Return valid JSON only, with every field filled."]
    reply = await llm([{"role": "user", "content": f"Answer briefly. {doc['quiz']['q']}"}], "blind")
    q["blind_match"] = _blind_match(reply, doc["quiz"]["answer"])
    if not q["blind_match"]:
        q["reject_reason"] = "blind_mismatch"
        return doc, ["A learner answering the quiz without the card gave a different answer; make the question "
                     "unambiguous with one short correct answer."]
    verdict = parse_json(await llm([{"role": "user", "content": _rubric_prompt(doc)}], "rubric"))
    q["rubric_pass"], q["rubric_criteria"], q["rubric_issues"] = judge_verdict(verdict, doc["level"])
    if not q["rubric_pass"]:
        q["reject_reason"] = "rubric"
        return doc, q["rubric_issues"]
    doc["status"] = "verified"
    return doc, []


async def build_card(
    spec: dict[str, str], evidence: list[dict[str, str]], llm: LlmFn, kg_version: str, max_attempts: int = MAX_ATTEMPTS
) -> dict[str, Any]:
    """Regenerate with the failing criteria fed back; the budget counts every call because `llm` does."""
    feedback: list[str] = []
    for attempt in range(1, max_attempts + 1):
        doc, feedback = await _attempt(spec, evidence, llm, kg_version, feedback)
        doc["attempts"] = attempt
        if doc["status"] == "verified":
            break
    return doc


def make_llm(client: GroqClient) -> LlmFn:
    async def call(messages: list[dict[str, str]], kind: str) -> str | None:
        if kind == "gen":
            # Thinking on (low) for the card itself; the blind pass and the judge must not think, or the budget doubles.
            return await client.chat(messages, max_tokens=GEN_TOKENS * 2, json_mode=True, reasoning="low", temperature=0.3)
        if kind == "rubric":
            return await client.chat(messages, max_tokens=RUBRIC_TOKENS, json_mode=True, reasoning="none", temperature=0.0)
        return await client.chat(messages, max_tokens=BLIND_TOKENS, reasoning="none", temperature=0.0, timeout=20.0)

    return call


async def set_status(key: str, status: str, reviewer: str, collection: Any, reason: str | None = None) -> bool:
    allowed_from = {"approved": {"verified"}, "rejected": {"draft", "verified", "approved"}}[status]
    fields: dict[str, Any] = {"status": status, "quality.reviewer": reviewer, "quality.reviewed_at": datetime.now(UTC)}
    if reason:
        fields["quality.reject_reason"] = reason
    res = await collection.update_one({"_id": key, "status": {"$in": sorted(allowed_from)}}, {"$set": fields})
    return bool(res.modified_count)


def read_keys(path: str) -> list[str]:
    lines = (ln.strip() for ln in Path(path).read_text(encoding="utf-8").splitlines())
    return [ln for ln in lines if ln and not ln.startswith("#")]


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--concepts", default="closed", help='"closed" (the 20 diagnosable concepts) or comma-separated ids')
    p.add_argument("--levels", default=LEVELS)
    p.add_argument("--bands", default=",".join(BANDS))
    p.add_argument("--lang", default="vi", choices=["vi", "en"])
    p.add_argument("--write", action="store_true", help="call the LLM and store cards (spends quota)")
    p.add_argument("--max-tokens-total", type=int, default=0, help="stop cleanly once real usage reaches N (0 = no ceiling)")
    p.add_argument("--resume", action="store_true", help="skip keys that already have a document, any status")
    p.add_argument("--retry-rejected", action="store_true",
                   help="rebuild only keys whose document is rejected; approved and verified are never touched")
    p.add_argument("--kuzu-copy", action="store_true", help="read a temp copy of the live Kuzu DB (the service holds its lock)")
    p.add_argument("--list", action="store_true", help="print stored cards")
    p.add_argument("--status", default="verified", choices=list(STATUSES))
    p.add_argument("--format", default="jsonl", choices=["jsonl"])
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--approve", metavar="CARD_KEY")
    p.add_argument("--approve-file", metavar="PATH", help="one key per line; only verified cards can be approved")
    p.add_argument("--reject", metavar="CARD_KEY")
    p.add_argument("--reason", default=None)
    p.add_argument("--reviewer", default="manual")
    return p.parse_args(argv)


async def _review_commands(args: argparse.Namespace) -> int:
    from api.core.database import mongodb_manager

    await mongodb_manager.connect()
    try:
        coll = mongodb_manager.db[COLLECTION]
        if args.list:
            cursor = coll.find({"status": args.status}).sort("_id", 1)
            if args.limit:
                cursor = cursor.limit(args.limit)
            async for doc in cursor:
                print(json.dumps({**doc, "key": doc["_id"]}, ensure_ascii=False, default=str))
            return 0
        if args.approve_file:
            keys = read_keys(args.approve_file)
            done = [k for k in keys if await set_status(k, "approved", args.reviewer, coll)]
            print(f"approved {len(done)}/{len(keys)}; skipped keys are missing or not in status verified")
            return 0 if len(done) == len(keys) else 1
        key, status = (args.approve, "approved") if args.approve else (args.reject, "rejected")
        ok = await set_status(key, status, args.reviewer, coll, args.reason)
    finally:
        await mongodb_manager.disconnect()
    print(f"{status}: {key}" if ok else f"not changed (missing, or not in a state that allows {status})")
    return 0 if ok else 1


async def main(argv: list[str] | None = None, llm: LlmFn | None = None) -> int:
    args = _args(argv)
    if args.list or args.approve or args.approve_file or args.reject:
        return await _review_commands(args)

    concepts = resolve_concepts(args.concepts)
    if not concepts:
        print("no --concepts given")
        return 2
    tmp = None
    try:
        if args.kuzu_copy:
            tmp, copy_path = prepare_kuzu_copy()
            print(f"kuzu copy: {copy_path}")
        from api.services.kg_service_v3 import get_kg_service

        kg = get_kg_service()
        kg_version = kg.get_kg_content_version()
        specs = plan(concepts, [x.strip() for x in args.levels.split(",") if x.strip()],
                     [x.strip() for x in args.bands.split(",") if x.strip()], args.lang, kg_version)
        print(f"kg_version={kg_version} policy={CARD_POLICY_VERSION} cards={len(specs)} est_tokens~{estimate_tokens(specs)}")
        if not args.write:
            for s in specs:
                print(f"  {s['concept_id']} {s['level']} {s['band']} {s['lang']} {s['key'][:12]}")
            print("dry-run: no API calls, nothing stored (pass --write to build)")
            return 0
        return await _write(args, kg, specs, kg_version, llm)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


async def _write(args: argparse.Namespace, kg: Any, specs: list[dict[str, str]], kg_version: str, llm: LlmFn | None) -> int:
    from api.core.database import mongodb_manager

    budget = TokenBudget(args.max_tokens_total)
    call = llm or make_llm(GroqClient(budget))
    built = skipped = 0
    by_status: Counter[str] = Counter()
    by_reason: Counter[str] = Counter()
    attempts: Counter[int] = Counter()
    await mongodb_manager.connect()
    try:
        coll = mongodb_manager.db[COLLECTION]
        existing = {d["_id"]: d.get("status") async for d in coll.find({"_id": {"$in": [s["key"] for s in specs]}}, {"status": 1})}
        try:
            for s in specs:
                status = existing.get(s["key"])
                # An approved card is live: only --reject may touch it, never a rebuild.
                if status == "approved" or (args.retry_rejected and status != "rejected") or (args.resume and status):
                    skipped += 1
                    continue
                doc = await build_card(s, await _expand(kg, s["concept_id"], s["level"]), call, kg_version)
                await coll.replace_one({"_id": doc["_id"]}, doc, upsert=True)
                built += 1
                by_status[doc["status"]] += 1
                attempts[doc["attempts"]] += 1
                if doc["status"] == "rejected":
                    by_reason[doc["quality"]["reject_reason"] or "unknown"] += 1
                print(f"  {s['key'][:12]} {s['concept_id']} {s['level']} {s['band']} -> {doc['status']} "
                      f"(attempts={doc['attempts']}" + (f", {doc['quality']['reject_reason']})" if doc["status"] == "rejected" else ")"))
        except BudgetExhausted as exc:
            print(f"stopped cleanly: {exc}")
    finally:
        await mongodb_manager.disconnect()
    print(f"built={built} verified={by_status['verified']} rejected={by_status['rejected']} "
          f"rejected_by_reason={dict(by_reason)} attempts={dict(sorted(attempts.items()))}")
    print(f"skipped={skipped} remaining={len(specs) - built - skipped} tokens_used={budget.used} calls={budget.calls}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
