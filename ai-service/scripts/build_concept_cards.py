"""Offline builder for shared concept cards. Dry-run by default; --write is the only path that calls an LLM."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.services.trace_cag.concept_cards import (  # noqa: E402
    CARD_POLICY_VERSION,
    COLLECTION,
    card_dependencies,
    card_key,
)

LlmFn = Callable[[list[dict[str, str]], bool], Awaitable[str | None]]

GEN_TOKENS = 900
BLIND_TOKENS = 250
BANDS = ("new", "developing", "mastered")
BAND_BRIEF = {
    "new": "Explain from the ground up, plainly.",
    "developing": "Focus on the mistakes learners make most often.",
    "mastered": "A short reminder plus exceptions only.",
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
    return len(specs) * (GEN_TOKENS + BLIND_TOKENS)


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


def _parse_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    match = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", str(text).lower()).strip()


def _blind_match(reply: str | None, answer: str) -> bool:
    return bool(reply) and bool(_norm(answer)) and _norm(answer) in _norm(reply)


async def build_card(spec: dict[str, str], evidence: list[dict[str, str]], llm: LlmFn, kg_version: str) -> dict[str, Any]:
    ids = {e["id"] for e in evidence}
    lang_name = "Vietnamese" if spec["lang"] == "vi" else "English"
    prompt = (
        f"Write a study card for the grammar/vocabulary concept '{spec['concept_id']}' for a CEFR {spec['level']} learner. "
        f"{BAND_BRIEF[spec['band']]} Explain in {lang_name}; examples stay in English. Use ONLY this evidence:\n"
        + "\n".join(f"- [{e['id']}] {e['text']}" for e in evidence)
        + '\nReturn JSON: {"body": str, "examples": [{"text": str, "evidence_id": str}], "quiz": {"q": str, "answer": str}}. '
        "Every example must cite an evidence_id from the list. The quiz answer must be short."
    )
    data = _parse_json(await llm([{"role": "user", "content": prompt}], True))
    quiz = (data or {}).get("quiz") or {}
    examples = (data or {}).get("examples") or []
    cited = [str(x.get("evidence_id")) for x in examples if isinstance(x, dict)]
    supported = bool(data) and bool(examples) and all(c in ids for c in cited)
    doc: dict[str, Any] = {
        "_id": spec["key"],
        "concept_id": spec["concept_id"], "level": spec["level"], "lang": spec["lang"], "band": spec["band"],
        "kg_version": kg_version, "policy_version": CARD_POLICY_VERSION,
        "dependencies": card_dependencies(kg_version),
        "body": str((data or {}).get("body") or ""),
        "examples": examples if supported else [],
        "quiz": {"q": str(quiz.get("q") or ""), "answer": str(quiz.get("answer") or "")},
        "evidence_ids": sorted(set(cited) & ids),
        "source_hash": card_key("|".join(sorted(f"{e['id']}={e['text']}" for e in evidence)), "", "", "", "", ""),
        "status": "rejected",
        "quality": {"blind_match": False, "evidence_supported": supported, "reviewer": None, "reviewed_at": None},
        "created_at": datetime.now(UTC),
    }
    if not (supported and doc["body"] and doc["quiz"]["q"] and doc["quiz"]["answer"]):
        return doc
    reply = await llm(
        [{"role": "user", "content": f"Answer briefly. {doc['quiz']['q']}"}], False
    )
    doc["quality"]["blind_match"] = _blind_match(reply, doc["quiz"]["answer"])
    doc["status"] = "verified" if doc["quality"]["blind_match"] else "rejected"
    return doc


async def _real_llm(messages: list[dict[str, str]], json_mode: bool) -> str | None:
    from api.core.groq_key_pool import get_available_groq_key, resolve_groq_model
    from api.services.trace_cag.llm_client import _qwen_reasoning_overrides, _throttled_post_json, groq_chat

    if not json_mode:
        return await groq_chat(messages, max_tokens=BLIND_TOKENS, temperature=0.0, timeout=20.0)
    key = await get_available_groq_key(estimated_tokens=GEN_TOKENS * 2)
    if not key:
        return None
    model = resolve_groq_model()
    # Reasoning stays on for generation (see CLAUDE.md); the blind pass goes through groq_chat, which switches it off.
    response = await _throttled_post_json(
        provider="groq",
        url="https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        payload={"model": model, "messages": messages, "max_tokens": GEN_TOKENS * 3, "temperature": 0.3,
                 "response_format": {"type": "json_object"}},
        timeout=90.0,
    )
    if response is None or response.status_code != 200:
        return None
    return str(response.json()["choices"][0]["message"]["content"] or "")


async def set_status(key: str, status: str, reviewer: str, collection: Any) -> bool:
    allowed_from = {"approved": {"verified"}, "rejected": {"draft", "verified", "approved"}}[status]
    res = await collection.update_one(
        {"_id": key, "status": {"$in": sorted(allowed_from)}},
        {"$set": {"status": status, "quality.reviewer": reviewer, "quality.reviewed_at": datetime.now(UTC)}},
    )
    return bool(res.modified_count)


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--concepts", default="", help="comma-separated KG concept ids")
    p.add_argument("--levels", default="B1")
    p.add_argument("--bands", default=",".join(BANDS))
    p.add_argument("--lang", default="vi", choices=["vi", "en"])
    p.add_argument("--write", action="store_true", help="call the LLM and store cards (spends quota)")
    p.add_argument("--approve", metavar="CARD_KEY")
    p.add_argument("--reject", metavar="CARD_KEY")
    p.add_argument("--reviewer", default="manual")
    return p.parse_args(argv)


async def main(argv: list[str] | None = None, llm: LlmFn | None = None) -> int:
    args = _args(argv)
    if args.approve or args.reject:
        from api.core.database import mongodb_manager

        await mongodb_manager.connect()
        try:
            key, status = (args.approve, "approved") if args.approve else (args.reject, "rejected")
            ok = await set_status(key, status, args.reviewer, mongodb_manager.db[COLLECTION])
        finally:
            await mongodb_manager.disconnect()
        print(f"{status}: {key}" if ok else f"not changed (missing, or not in a state that allows {status})")
        return 0 if ok else 1

    concepts = [c.strip() for c in args.concepts.split(",") if c.strip()]
    if not concepts:
        print("no --concepts given")
        return 2
    from api.services.kg_service_v3 import get_kg_service

    kg = get_kg_service()
    kg_version = kg.get_kg_content_version()
    specs = plan(concepts, [x.strip() for x in args.levels.split(",") if x.strip()],
                 [x.strip() for x in args.bands.split(",") if x.strip()], args.lang, kg_version)
    print(f"kg_version={kg_version} policy={CARD_POLICY_VERSION} cards={len(specs)} est_tokens~{estimate_tokens(specs)}")
    for s in specs:
        print(f"  {s['concept_id']} {s['level']} {s['band']} {s['lang']} {s['key'][:12]}")
    if not args.write:
        print("dry-run: no API calls, nothing stored (pass --write to build)")
        return 0

    from api.core.database import mongodb_manager

    await mongodb_manager.connect()
    try:
        collection = mongodb_manager.db[COLLECTION]
        for s in specs:
            doc = await build_card(s, await _expand(kg, s["concept_id"], s["level"]), llm or _real_llm, kg_version)
            await collection.replace_one({"_id": doc["_id"]}, doc, upsert=True)
            print(f"  {s['key'][:12]} -> {doc['status']}")
    finally:
        await mongodb_manager.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
