"""Pure rules for AI-drafted `question_bank` items: blueprint, prompt, shape, dedup, provenance.

The script `scripts/generate_question_bank.py` does the I/O. Everything here is
deterministic so it can be tested without a model: a draft is a request, and
`shape_problems`, the item rules (ai-service) and two blind answers are the law.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.blank_contract import count_gaps, normalize_gap_markers, question_bank_problems

PROMPT_VERSION = "qbank-gen-v1"
DESCRIPTOR_VERSION = "descriptors-v1"
GENERATOR = "generate_question_bank"
LEVELS = ("A2", "B1", "B2", "C1", "C2")  # A1 is never drawn for a promotion exam
# Active items the bank should hold per level once a reviewer has worked through the drafts.
TARGET_ACTIVE = {"A2": 40, "B1": 40, "B2": 40, "C1": 60, "C2": 60}
# Drafts to ask for: about a third are lost to the checks and to review.
DEFAULT_DRAFTS = {"A2": 55, "B1": 55, "B2": 55, "C1": 80, "C2": 80}
# 40% grammar in context, 40% vocabulary/collocation in a sentence, 20% cloze passage.
BLUEPRINT = {"grammar": 0.4, "vocabulary": 0.4, "cloze": 0.2}
CLOZE_MAX_WORDS = 60
OPTIONS = 4
JACCARD_DUPLICATE = 0.8
BATCH_SIZE = 8
# What ai-service's item rules know each kind as.
LINT_UI_TYPE = {"grammar": "multiple_choice", "vocabulary": "collocation_choice", "cloze": "reading_comprehension"}

# Focus areas a batch is asked to cover, rotated so drafts do not collapse onto one point.
# Paraphrased in the spirit of the CEFR Companion Volume (2020) scales; not quoted from it.
DESCRIPTORS: dict[str, dict[str, tuple[str, ...]]] = {
    "A2": {
        "grammar": ("past simple vs present perfect", "comparatives and superlatives", "modals of ability and permission",
                    "countable and uncountable quantifiers", "going to vs will for plans and predictions"),
        "vocabulary": ("everyday verb + noun collocations", "describing people and places", "shopping, travel and health words",
                       "common prepositions of time and place", "phrasal verbs of daily routine"),
        "cloze": ("a short message to a friend", "a notice or timetable", "a simple description of a weekend"),
    },
    "B1": {
        "grammar": ("first and second conditionals", "past perfect vs past simple", "passive voice in common tenses",
                    "reported speech of statements and questions", "relative clauses with who, which and whose"),
        "vocabulary": ("work and study collocations", "adjective + preposition pairs", "common phrasal verbs with several meanings",
                       "expressing opinion and agreement", "word families (noun, verb, adjective forms)"),
        "cloze": ("a short email about a plan", "an account of a trip", "a review of a film or book"),
    },
    "B2": {
        "grammar": ("third conditional and mixed conditionals", "wish and if only", "causative have and get",
                    "participle clauses", "future perfect and future continuous", "modals of deduction in the past"),
        "vocabulary": ("collocations with make, do, take and give", "abstract nouns and their verbs", "linking words of contrast and concession",
                       "phrasal verbs with abstract meanings", "words easily confused by a near-synonym"),
        "cloze": ("a news report on a social trend", "a short argumentative paragraph", "a formal letter of complaint"),
    },
    "C1": {
        "grammar": ("inversion after negative adverbials", "cleft and pseudo-cleft sentences", "subjunctive and mandative should",
                    "complex noun phrases and nominalisation", "advanced passive and impersonal reporting structures",
                    "ellipsis and substitution in formal prose"),
        "vocabulary": ("low-frequency collocations (draw, bear, hold)", "formal vs informal register of near-synonyms",
                       "idiomatic expressions in context", "academic verbs of argument and evidence",
                       "connotation: neutral, positive and negative shades of a word"),
        "cloze": ("an academic abstract", "an opinion column with hedged claims", "a report summarising findings"),
    },
    "C2": {
        "grammar": ("fronting and inversion for emphasis", "Had/Were/Should inversion in conditionals", "subtle aspect and modality distinctions",
                    "rare cohesive devices (notwithstanding, whereby, insofar as)", "stylistic word order and parenthetical clauses",
                    "ellipsis, substitution and gapping in literary or legal prose", "subjunctive in formal and fixed expressions"),
        "vocabulary": ("range: the precise word among close synonyms in an abstract context", "register clash: a word wrong for its formality",
                       "connotation and implicature of near-synonyms", "hedging and stance vocabulary", "idiom and low-frequency fixed expressions",
                       "word formation: choosing the right affix or derived form", "collocations typical of academic and professional writing"),
        "cloze": ("an essay passage with a concessive argument", "a reflective literary or cultural commentary", "a policy or legal-style paragraph"),
    },
}

SYSTEM_PROMPT = (
    "You write original multiple-choice questions for a CEFR level exam in an English-learning app. "
    "Never reproduce or imitate the wording of any published exam item (Cambridge, IELTS, TOEFL, Oxford or similar). "
    "Reply with one JSON object and nothing else."
)


@dataclass
class Batch:
    level: str
    kind: str
    focus: str
    size: int


@dataclass
class Draft:
    level: str
    kind: str
    focus: str
    prompt: str
    options: list[str]
    answer: str
    explanation: str
    grammar_point: str | None = None
    concept_id: str | None = None
    review: dict[str, Any] = field(default_factory=dict)


def split_blueprint(count: int) -> dict[str, int]:
    """`count` drafts split 40/40/20; the cloze share takes the rounding remainder."""
    grammar = round(count * BLUEPRINT["grammar"])
    vocabulary = round(count * BLUEPRINT["vocabulary"])
    return {"grammar": grammar, "vocabulary": vocabulary, "cloze": count - grammar - vocabulary}


def plan_batches(level: str, count: int, batch_size: int = BATCH_SIZE) -> list[Batch]:
    """Batches that rotate through the level's focus areas, one kind per batch."""
    if level not in DESCRIPTORS:
        raise ValueError(f"no drafts for level {level}")
    batches: list[Batch] = []
    for kind, quota in split_blueprint(count).items():
        focuses = DESCRIPTORS[level][kind]
        turn = 0
        while quota > 0:
            size = min(batch_size, quota)
            batches.append(Batch(level, kind, focuses[turn % len(focuses)], size))
            quota -= size
            turn += 1
    return batches


def generation_prompt(batch: Batch) -> tuple[str, str]:
    """(system, user) for one batch, version `qbank-gen-v1`."""
    shape = {
        "grammar": "one sentence with exactly one gap written ___ that tests the focus grammar point in context",
        "vocabulary": "one sentence with exactly one gap written ___ that tests word choice or collocation in context",
        "cloze": f"a passage of at most {CLOZE_MAX_WORDS} words with exactly one gap written ___ that tests the focus in context",
    }[batch.kind]
    user = (
        f"TASK: write {batch.size} multiple-choice questions at CEFR level {batch.level}.\n"
        f"FOCUS: {batch.focus}\n"
        f"EACH QUESTION: {shape}.\n"
        f"- Exactly {OPTIONS} options; exactly one is correct for a careful native speaker in this context. The other three must "
        "be plausible but clearly wrong here, not merely less common. Never leave two options that a good editor would accept.\n"
        "- Options are single words or short phrases of similar length; no 'all of the above', no 'both A and B'.\n"
        "- Do not write the correct answer anywhere else in the question.\n"
        f"- Every question must be pitched at {batch.level}: neither easier nor harder.\n"
        "- Cover different sub-points and topics; no two questions may share a sentence frame.\n"
        "- 'answer' is the full text of the correct option, identical to one entry of 'options'.\n"
        "- 'explanation' is one sentence naming the rule or the reason the other options fail.\n"
        "- 'grammar_point' names the grammar point (null for vocabulary); 'concept_id' is null unless you are certain of an id.\n"
        'Return {"questions":[{"prompt":"...","options":["..","..","..",".."],"answer":"..","explanation":"..",'
        '"grammar_point":null,"concept_id":null}]}'
    )
    return SYSTEM_PROMPT, user


def editor_prompt(items: list[dict[str, Any]]) -> str:
    """Ask which options a careful editor would accept; more than the key means ambiguity."""
    import json

    lines = [
        json.dumps({"n": n, "question": item["question"], "options": item["options"]}, ensure_ascii=False)
        for n, item in enumerate(items)
    ]
    return (
        "You are a careful editor checking multiple-choice English questions for ambiguity. For each question "
        "list the 0-based index of EVERY option that is acceptable in the gap, even if it is less natural, rarer or "
        "slightly more formal than another. Do not guess the author's intention.\n\nQUESTIONS (one JSON object per line):\n"
        + "\n".join(lines)
        + '\n\nReturn {"answers":[{"n":<n>,"accepted":[<index>,...]}]}'
    )


def parse_accepted(reply: Any, count: int) -> dict[int, list[int]]:
    """n -> accepted option indexes; an item the reply does not cover is missing."""
    answers = reply.get("answers") if isinstance(reply, dict) else None
    found: dict[int, list[int]] = {}
    for entry in answers if isinstance(answers, list) else []:
        accepted = entry.get("accepted") if isinstance(entry, dict) else None
        if isinstance(entry, dict) and isinstance(entry.get("n"), int) and isinstance(accepted, list):
            found[entry["n"]] = [i for i in accepted if isinstance(i, int) and not isinstance(i, bool)]
    return {n: picks for n, picks in found.items() if 0 <= n < count}


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text))


def draft_from_raw(raw: Any, batch: Batch) -> Draft | None:
    """A Draft from one model-written object, or None when it is not even the right shape."""
    if not isinstance(raw, dict) or not isinstance(raw.get("prompt"), str):
        return None
    options = raw.get("options")
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        return None
    if not isinstance(raw.get("answer"), str):
        return None
    grammar_point = raw.get("grammar_point")
    concept_id = raw.get("concept_id")
    return Draft(
        level=batch.level,
        kind=batch.kind,
        focus=batch.focus,
        prompt=re.sub(r"_{2,}|\{blank\}", "___", raw["prompt"]).strip(),
        options=[o.strip() for o in options],
        answer=raw["answer"].strip(),
        explanation=str(raw.get("explanation") or "").strip(),
        grammar_point=grammar_point.strip() if isinstance(grammar_point, str) and grammar_point.strip() else None,
        concept_id=concept_id.strip() if isinstance(concept_id, str) and concept_id.strip() else None,
    )


def normalise_option(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def shape_problems(draft: Draft) -> list[str]:
    """Why the draft cannot be a question-bank row; [] when its shape is sound."""
    problems: list[str] = []
    if count_gaps(draft.prompt) != 1:
        problems.append("the prompt needs exactly one gap")
    if draft.kind == "cloze" and _word_count(draft.prompt) > CLOZE_MAX_WORDS:
        problems.append(f"the cloze passage is longer than {CLOZE_MAX_WORDS} words")
    if len(draft.options) != OPTIONS:
        problems.append(f"needs exactly {OPTIONS} options")
    keys = [normalise_option(o) for o in draft.options]
    if any(not k for k in keys) or len(set(keys)) != len(keys):
        problems.append("options are empty or repeat")
    if any("___" in o or len(o.split()) > 8 for o in draft.options):
        problems.append("an option is a gap or too long")
    if draft.answer not in draft.options or sum(
        normalise_option(o) == normalise_option(draft.answer) for o in draft.options
    ) != 1:
        problems.append("the answer must be exactly one of the options")
    if len(draft.explanation) < 10:
        problems.append("needs an explanation")
    problems += question_bank_problems(draft.prompt, "mcq", draft.options, {"correct": draft.answer})
    return problems


_PRONOUNS = frozenset({"him", "her", "them", "me", "us", "it"})
_NOUN_PHRASE_START = frozenset({"the", "a", "an", "my", "his", "her", "their", "our", "its", "your",
                                "this", "that", "these", "those"})


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def cue_problems(draft: Draft) -> list[str]:
    """Flaws a blind answer and the item rules miss; each was found by review of the first prod drafts.

    ponytail: token heuristics, no parser. "did it become ___ the norm"-style keys
    are refused along with the real errors; a lost draft is cheaper than a broken exam item.
    """
    before, _, after = draft.prompt.partition("___")
    key, head, tail = _tokens(draft.answer), _tokens(before), _tokens(after)
    problems: list[str] = []
    # "___ the committee reviewed" keyed "Had the committee": the key repeats the words beside the gap.
    if key and any(key[-n:] == tail[:n] or key[:n] == head[-n:] for n in range(1, min(3, len(key)) + 1)):
        problems.append("the answer repeats the words next to the gap")
    # "managed to ___ her landlord" keyed "get him to": a pronoun inside the key plus the stem's own noun.
    next_word = re.match(r"\s*([A-Za-z']+)", after)
    if next_word and next_word.group(1).lower() in _NOUN_PHRASE_START and _PRONOUNS & set(key[1:]):
        problems.append("the answer carries a pronoun for the noun that follows the gap")
    # "Notwithstanding" against "Notwithstanding of/to/from": the one option the others all contain.
    distractors = [_tokens(o) for o in draft.options if normalise_option(o) != normalise_option(draft.answer)]
    if key and distractors and all(
        len(d) > len(key) and any(d[i:i + len(key)] == key for i in range(len(d) - len(key) + 1)) for d in distractors
    ):
        problems.append("every distractor contains the answer, so it can be picked without the grammar")
    return problems


def shuffled(options: list[str], rng: random.Random, *, differ_from: list[str] | None = None) -> list[str]:
    """A shuffled copy; with `differ_from`, an order other than that one when one exists."""
    order = list(options)
    for _ in range(8):
        rng.shuffle(order)
        if differ_from is None or order != differ_from:
            break
    return order


# ---- duplicates ----

def stem_key(prompt: str) -> str:
    """Two prompts with this key are the same question to a learner."""
    return " ".join(re.findall(r"[a-z0-9']+", prompt.lower()))


def jaccard(a: str, b: str) -> float:
    left, right = set(a.split()), set(b.split())
    return len(left & right) / len(left | right) if left | right else 0.0


class StemIndex:
    """Every stem already known (bank rows incl. inactive, placement, this run's own)."""

    def __init__(self, prompts: list[str] = ()) -> None:
        self._keys: list[str] = []
        self._exact: set[str] = set()
        for prompt in prompts:
            self.add(prompt)

    def add(self, prompt: str) -> None:
        key = stem_key(prompt)
        if key and key not in self._exact:
            self._exact.add(key)
            self._keys.append(key)

    def duplicate_of(self, prompt: str) -> bool:
        key = stem_key(prompt)
        return key in self._exact or any(jaccard(key, other) >= JACCARD_DUPLICATE for other in self._keys)


# ---- what other layers are handed ----

def lint_exercise(question: Any, kind: str | None = None) -> dict[str, Any]:
    """The exercise shape ai-service's item rules read, from a Draft or a QuestionItem row."""
    from app.services.level_exam_service import correct_option

    if isinstance(question, Draft):
        prompt, options, answer, kind = question.prompt, question.options, question.answer, question.kind
    else:
        prompt = question.prompt
        options = [str(o) for o in (question.options or [])]
        answer = correct_option(question)
        provenance = question.provenance if isinstance(question.provenance, dict) else {}
        kind = kind or (provenance.get("blueprint") or {}).get("kind")
    return {
        "ui_type": LINT_UI_TYPE.get(kind or "grammar", "multiple_choice"),
        "question": normalize_gap_markers(prompt),
        "options": list(options),
        "correct_answer": answer,
    }


def build_provenance(
    draft: Draft,
    *,
    model: str,
    original_order: list[str],
    shuffled_order: list[str],
    original_pick: str | None,
    shuffled_pick: str | None,
    accepted: list[str],
    lint_warnings: list[str],
    concept_ids: list[str],
    now: datetime | None = None,
) -> dict[str, Any]:
    """What a reviewer needs to see: the target, both blind picks, the options an editor accepts, lint warnings."""
    return {
        "origin": "ai",
        "generator": GENERATOR,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "descriptor_version": DESCRIPTOR_VERSION,
        "generated_at": (now or datetime.now(UTC)).isoformat(),
        "blueprint": {"level": draft.level, "kind": draft.kind, "focus": draft.focus},
        "grammar_point": draft.grammar_point,
        "concept_ids": concept_ids,
        "verification": {
            "method": "blind-answer-v1",
            "original_order": original_order,
            "shuffled_order": shuffled_order,
            "original_pick": original_pick,
            "shuffled_pick": shuffled_pick,
            "accepted_options": accepted,
        },
        "lint_warnings": lint_warnings,
        "edited": False,
    }
