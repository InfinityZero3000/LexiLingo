"""Draft C1/C2 (and A2-B2) exam questions with a model, then check them before a person reviews.

Every draft passes, in order: shape, duplicate check against the whole bank (inactive
`learning_eval` rows and the placement test included), ai-service item rules, two blind
answers by the model (stored option order, then shuffled; both must equal the key), and an
"which other options would a careful editor accept" check (more than the key drops it).
Survivors are written `is_active=False, review_state="needs_review"`: nothing reaches a learner
until an admin approves it in the Content Lab. Dry-run is the default and writes nothing.

    venv/bin/python3 -m scripts.generate_question_bank --level C2 --count 16 --max-calls 20
    venv/bin/python3 -m scripts.generate_question_bank --write --max-calls 160

If the item-rules service cannot answer, nothing is written and the exit code is 2: an
unlinted question must not wait in the review queue looking checked. This spends Groq quota
(qwen reasoning stays on, as for generation elsewhere); `--max-calls` bounds it.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.clients import ai_service_client  # noqa: E402
from app.models.content import GrammarItem, QuestionItem  # noqa: E402
from app.services import question_bank_builder as builder  # noqa: E402
from app.services.exercise_generation import VerificationUnavailable, verify_exercises  # noqa: E402
from app.services.passage_source import GroqChat, PassageRefused, groq_keys, log  # noqa: E402
from app.services.question_review import NEEDS_REVIEW  # noqa: E402

load_dotenv()

GROQ_MODEL = os.getenv("QBANK_GEN_MODEL", "qwen/qwen3.8-27b")
# Generation keeps reasoning on (CLAUDE.md): json_object pins the output, so thinking costs no parseability.
REASONING_EFFORT = "medium"
CALLS_PER_BATCH = 4  # draft, blind (stored order), blind (shuffled), editor
DROP_REASONS = (
    "no_reply", "shape", "duplicate", "lint_blocking", "blind_disagree",
    "shuffled_disagree", "two_acceptable", "editor_disagrees",
)


class Unavailable(RuntimeError):
    """A checker could not answer; a draft it did not check is never written."""


class Report:
    def __init__(self) -> None:
        self.drafted: Counter[str] = Counter()
        self.kept: Counter[str] = Counter()
        self.written: Counter[str] = Counter()
        self.dropped: dict[str, Counter[str]] = {}
        self.calls = 0

    def drop(self, level: str, reason: str, n: int = 1) -> None:
        self.dropped.setdefault(level, Counter())[reason] += n

    def lines(self, *, write: bool) -> list[str]:
        out = []
        for level in builder.LEVELS:
            if not self.drafted[level] and level not in self.dropped:
                continue
            drops = self.dropped.get(level, Counter())
            reasons = ", ".join(f"{r}={drops[r]}" for r in DROP_REASONS if drops[r]) or "none"
            out.append(
                f"  {level}: drafted {self.drafted[level]}, kept {self.kept[level]}, "
                f"{'written' if write else 'would write'} {self.written[level]}; dropped: {reasons}"
            )
        out.append(f"  model calls: {self.calls}")
        return out


def _new_item(draft: builder.Draft, provenance: dict[str, Any], grammar_id: Any, concept_ids: list[str]) -> QuestionItem:
    return QuestionItem(
        prompt=draft.prompt,
        question_type="mcq",
        options=draft.options,
        answer={"correct": draft.answer},
        explanation=draft.explanation,
        difficulty_level=draft.level,
        tags=["ai_draft", f"qbank:{draft.kind}", *[f"concept_id:{c}" for c in concept_ids]],
        is_active=False,
        review_state=NEEDS_REVIEW,
        provenance=provenance,
        grammar_id=grammar_id,
    )


def _picks(reply: Any) -> dict[int, int]:
    answers = reply.get("answers") if isinstance(reply, dict) else None
    return {
        a["n"]: a["index"]
        for a in answers if isinstance(answers, list) and isinstance(a, dict)
        if isinstance(a.get("n"), int) and isinstance(a.get("index"), int)
    }


def _exercise(draft: builder.Draft, n: int, options: list[str]) -> dict[str, Any]:
    return {
        "id": str(n),
        "ui_type": builder.LINT_UI_TYPE[draft.kind],
        "question": draft.prompt,
        "options": options,
        "correct_answer": draft.answer,
    }


Ask = Callable[[str, str, str], Awaitable[dict]]


async def _blind(drafts: list[builder.Draft], orders: list[list[str]], ask: Ask, label: str):
    """(indexes of drafts whose blind answer equals the key, pick text per draft index)."""
    captured: dict[str, Any] = {}

    async def call(prompt: str) -> dict:
        captured["reply"] = await ask(builder.SYSTEM_PROMPT, prompt, label)
        return captured["reply"]

    exercises = [_exercise(d, i, o) for i, (d, o) in enumerate(zip(drafts, orders, strict=True))]
    first = drafts[0]
    try:
        kept, _ = await verify_exercises(
            exercises, course_title="CEFR level exam question bank", level=first.level,
            lesson_title=f"{first.kind}: {first.focus}", call=call,
        )
    except (VerificationUnavailable, PassageRefused) as exc:
        raise Unavailable(f"blind answer ({label}): {exc}") from exc
    # `verify_exercises` numbers the questions it sends 0..n-1 in the order given, so n is our index.
    chosen = {
        n: orders[n][i] for n, i in _picks(captured.get("reply")).items() if 0 <= n < len(orders) and 0 <= i < len(orders[n])
    }
    return {int(e["id"]) for e in kept}, chosen


async def process_batch(
    batch: builder.Batch,
    *,
    ask: Ask,
    stems: builder.StemIndex,
    grammar_ids: dict[str, Any],
    rng: random.Random,
    report: Report,
    model: str = GROQ_MODEL,
    now: datetime | None = None,
) -> list[QuestionItem]:
    level = batch.level
    system, user = builder.generation_prompt(batch)
    try:
        reply = await ask(system, user, f"{level} {batch.kind} draft")
    except PassageRefused as exc:
        log(f"    {level} {batch.kind}: {exc}")
        report.drop(level, "no_reply", batch.size)
        return []
    raw = reply.get("questions") if isinstance(reply, dict) else None
    raw = raw if isinstance(raw, list) else []
    report.drafted[level] += len(raw)

    alive: list[builder.Draft] = []
    for entry in raw:
        draft = builder.draft_from_raw(entry, batch)
        if draft is None or builder.shape_problems(draft):
            report.drop(level, "shape")
        elif builder.cue_problems(draft):
            report.drop(level, "cue")
        elif stems.duplicate_of(draft.prompt):
            report.drop(level, "duplicate")
        else:
            draft.options = builder.shuffled(draft.options, rng)
            alive.append(draft)
    if not alive:
        return []

    verdicts = await ai_service_client.content_lint(level, [builder.lint_exercise(d) for d in alive])
    if verdicts is None:
        raise Unavailable("the item-rules service (ai-service /internal/content-lint) did not answer")
    warnings: dict[int, list[str]] = {}
    linted: list[builder.Draft] = []
    for draft, verdict in zip(alive, verdicts, strict=True):
        if verdict["blocking"]:
            report.drop(level, "lint_blocking")
        else:
            warnings[id(draft)] = list(verdict["warnings"])
            linted.append(draft)
    if not linted:
        return []

    original = [d.options for d in linted]
    ok_a, pick_a = await _blind(linted, original, ask, f"{level} blind")
    survivors = [d for i, d in enumerate(linted) if i in ok_a]
    report.drop(level, "blind_disagree", len(linted) - len(survivors))
    if not survivors:
        return []

    reordered = [builder.shuffled(d.options, rng, differ_from=d.options) for d in survivors]
    ok_b, pick_b = await _blind(survivors, reordered, ask, f"{level} shuffled")
    finalists = [i for i in range(len(survivors)) if i in ok_b]
    report.drop(level, "shuffled_disagree", len(survivors) - len(finalists))
    if not finalists:
        return []

    editor_items = [{"question": survivors[i].prompt, "options": survivors[i].options} for i in finalists]
    try:
        accepted = builder.parse_accepted(await ask(builder.SYSTEM_PROMPT, builder.editor_prompt(editor_items), f"{level} editor"), len(editor_items))
    except PassageRefused as exc:
        raise Unavailable(f"editor check: {exc}") from exc

    rows: list[QuestionItem] = []
    for position, i in enumerate(finalists):
        draft = survivors[i]
        picks = accepted.get(position)
        key_index = draft.options.index(draft.answer)
        if picks is None or key_index not in picks:
            report.drop(level, "editor_disagrees")
            continue
        if len(set(picks)) > 1:
            report.drop(level, "two_acceptable")
            continue
        if stems.duplicate_of(draft.prompt):
            report.drop(level, "duplicate")
            continue
        stems.add(draft.prompt)
        concept_ids = await _kg_confirmed(draft.concept_id)
        provenance = builder.build_provenance(
            draft, model=model, original_order=draft.options, shuffled_order=reordered[i],
            original_pick=pick_a.get(linted.index(draft)), shuffled_pick=pick_b.get(i),
            accepted=[draft.options[p] for p in sorted(set(picks))],
            lint_warnings=warnings[id(draft)], concept_ids=concept_ids, now=now,
        )
        grammar_id = grammar_ids.get(builder.stem_key(draft.grammar_point or ""))
        rows.append(_new_item(draft, provenance, grammar_id, concept_ids))
    report.kept[level] += len(rows)
    return rows


async def _kg_confirmed(concept_id: str | None) -> list[str]:
    """The concept id only when the knowledge graph returns exactly that id."""
    if not concept_id:
        return []
    found = await ai_service_client.kg_concepts(ids=[concept_id])
    return [concept_id] if found and any(entry.get("id") == concept_id for entry in found) else []


async def known_stems(db: AsyncSession) -> builder.StemIndex:
    from app.routes.proficiency import PLACEMENT_QUESTIONS

    rows = (await db.execute(select(QuestionItem.prompt))).scalars().all()
    return builder.StemIndex([*rows, *(q["question"] for q in PLACEMENT_QUESTIONS)])


async def grammar_id_map(db: AsyncSession) -> dict[str, Any]:
    rows = (await db.execute(select(GrammarItem.id, GrammarItem.title))).all()
    return {builder.stem_key(title): gid for gid, title in rows}


async def run(
    args: argparse.Namespace, db: AsyncSession, chat: GroqChat, *, now: datetime | None = None
) -> Report:
    report = Report()
    levels = [args.level] if args.level else list(builder.LEVELS)

    # No quota is spent on drafts nothing could check.
    probe = {"ui_type": "multiple_choice", "question": "She {blank} home.", "options": ["went", "goes", "go"], "correct_answer": "went"}
    if await ai_service_client.content_lint("B1", [probe]) is None:
        raise Unavailable("the item-rules service (ai-service /internal/content-lint) did not answer")

    async def ask(system: str, user: str, label: str) -> dict:
        report.calls += 1
        return await chat.complete_json(system=system, user=user, label=label)

    stems = await known_stems(db)
    grammar_ids = await grammar_id_map(db)
    rng = random.Random(args.seed)
    for level in levels:
        count = args.count if args.count else builder.DEFAULT_DRAFTS[level]
        for batch in builder.plan_batches(level, count, args.batch_size):
            if report.calls + CALLS_PER_BATCH > args.max_calls:
                log(f"--max-calls {args.max_calls} reached; stopping before {level} {batch.kind}")
                return report
            rows = await process_batch(
                batch, ask=ask, stems=stems, grammar_ids=grammar_ids, rng=rng, report=report, now=now
            )
            if args.write and rows:
                db.add_all(rows)
                await db.commit()
            report.written[level] += len(rows)
    return report


async def main(args: argparse.Namespace) -> int:
    if not groq_keys():
        print("REFUSED: set GROQ_API_KEYS (or GROQ_API_KEY) in backend-service/.env", file=sys.stderr)
        return 1
    from app.core.database import AsyncSessionLocal

    async with httpx.AsyncClient() as client, AsyncSessionLocal() as db:
        chat = GroqChat(client, groq_keys(), GROQ_MODEL, args.concurrency, args.delay, REASONING_EFFORT)
        try:
            report = await run(args, db, chat)
        except Unavailable as exc:
            await db.rollback()
            print(f"UNAVAILABLE: {exc}; nothing from this batch was written", file=sys.stderr)
            return 2
    print("written as needs_review (inactive)" if args.write else "dry run, nothing written")
    print("\n".join(report.lines(write=args.write)))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--level", choices=builder.LEVELS, help="one level (default: every level)")
    parser.add_argument("--count", type=int, help="drafts to ask for per level (default: see DEFAULT_DRAFTS)")
    parser.add_argument("--write", action="store_true", help="save survivors as needs_review rows (default: dry run)")
    parser.add_argument("--max-calls", type=int, default=160, help="stop before a batch that could pass this many model calls")
    parser.add_argument("--batch-size", type=int, default=builder.BATCH_SIZE)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--delay", type=float, default=6.0, help="seconds to pause before each model call")
    parser.add_argument("--seed", type=int, default=2026)
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(parse_args())))
