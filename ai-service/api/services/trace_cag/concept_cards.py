"""Shared per-concept cards: the learner's mastery band picks the card, the card holds no learner data."""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Mapping

logger = logging.getLogger(__name__)

COLLECTION = "tracecag_concept_cards"
CARD_POLICY_VERSION = "card-v1"
LOOKUP_TIMEOUT_S = 0.05
CACHE_MAX_ENTRIES = 2000
CACHE_TTL_S = 600.0
# A reject runs in another process (build_concept_cards.py), so a served card is re-read this often.
APPROVED_RECHECK_S = 60.0
BAND_NEW_BELOW = 0.40
BAND_DEVELOPING_BELOW = 0.70
MAX_SERVED_EVIDENCE = 3
# Calibrated 2026-12-01 on prod MiniLM (232 generated questions, seeded 50/50 split, precision target 0.90 on
# the calibration half). Held-out: precision 0.88 [0.74, 0.95], coverage 0.47 [0.37, 0.58]; 3 of 5 errors were
# neighbouring concepts (tense_confusion→past_simple, article_omission→article_the_specific).
QUESTION_SIM_MIN = 0.31
QUESTION_MARGIN_MIN = 0.11
QUESTION_TIMEOUT_S = 0.15
QUESTION_INTENTS = frozenset({"ask", "explain"})
QUESTION_MAX_CHARS = 300
MATRIX_SELF_CHECK_MIN_COS = 0.95
SERVABLE_SOURCES = frozenset({"root_cause", "question"})
STATUSES = ("draft", "verified", "approved", "rejected")

_cache: "OrderedDict[str, tuple[float, dict[str, Any] | None]]" = OrderedDict()


@dataclass(frozen=True)
class CardLookup:
    hit: bool
    card: dict[str, Any] | None
    key: str
    band: str
    reason: str
    concept_id: str = ""
    would_hit_any_status: bool = False
    concept_source: str = "none"
    question_sim: float | None = None
    lookup_ms: float | None = None
    map_top: str | None = None
    map_sim: float | None = None
    map_margin: float | None = None
    map_vec_source: str | None = None
    map_flags: tuple[str, ...] = ()
    map_reason: str | None = None

    @property
    def servable(self) -> bool:
        """A seed is only a guess at what the turn is about, so it is measured but never served."""
        return self.hit and self.concept_source in SERVABLE_SOURCES

    def as_state(self, served: bool = False) -> dict[str, Any]:
        return {
            "key": self.key,
            "band": self.band,
            "hit": self.hit,
            "would_hit_any_status": self.would_hit_any_status,
            "reason": self.reason,
            "concept_id": self.concept_id,
            "concept_source": self.concept_source,
            "question_sim": self.question_sim,
            "lookup_ms": self.lookup_ms,
            "servable": self.servable,
            "map_top": self.map_top,
            "map_sim": self.map_sim,
            "map_margin": self.map_margin,
            "map_vec_source": self.map_vec_source,
            "map_flags": list(self.map_flags),
            "map_reason": self.map_reason,
            "served": served,
        }


def card_lang(native_language: str | None) -> str:
    return "vi" if str(native_language or "").strip().lower() in {"vi", "vietnamese", "tiếng việt"} else "en"


def card_key(concept_id: str, level: str, lang: str, band: str, kg_version: str, policy_version: str) -> str:
    raw = "\x1f".join([concept_id, level.strip().upper(), lang, band, kg_version, policy_version])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def mastery_band(state_row: Mapping[str, Any] | None) -> str:
    value = (state_row or {}).get("mastery_probability")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "new"
    if value < BAND_NEW_BELOW:
        return "new"
    if value < BAND_DEVELOPING_BELOW:
        return "developing"
    return "mastered"


def card_dependencies(kg_version: str, policy_version: str = CARD_POLICY_VERSION) -> list[str]:
    return [f"kg:tracecag:main@{kg_version}", f"policy:tracecag:card@{policy_version}"]


@functools.cache
def card_concepts() -> frozenset[str]:
    from api.services.trace_cag.nodes_v2 import DIAGNOSIS_LABELS

    return frozenset(v for v in DIAGNOSIS_LABELS.values() if v)


CARD_CONCEPT_DESCRIPTIONS: dict[str, str] = {
    "concept:error.article_omission": "Leaving out a needed article (a, an, the) before a noun. missing article; forgot the; I have car; need an article; when must I use an article",
    "concept:error.missing_auxiliary": "Leaving out an auxiliary verb such as do, does, did, have, will. missing do or does in questions; I not like; she not go; forgot the helping verb; negative and question forms",
    "concept:error.missing_copula": "Leaving out the verb be (am, is, are). missing is or are; she very happy; I student; why do we need to be; sentence without a verb",
    "concept:error.object_pronoun": "Mixing subject and object pronouns (I/me, he/him, she/her, they/them). me and him went; give it to I; when to use me or I; object pronouns; pronoun case",
    "concept:error.preposition_confusion": "Choosing the wrong preposition (in, on, at, to, for, of, with). in or on or at; depend of vs depend on; prepositions of time and place; which preposition should I use",
    "concept:error.subject_pronoun_drop": "Dropping the subject pronoun of a sentence (it, he, she, they, I). missing subject; is raining without it; sentence needs a subject; why can't I leave out the subject",
    "concept:error.tense_confusion": "Using the wrong verb tense or mixing tenses. which tense should I use; present or past; tense mistakes; mixing tenses in one story; verb tenses",
    "concept:error.wrong_word_form": "Using the wrong form of a word, such as noun for adjective or adverb. success or successful; adjective vs adverb; word forms; -ly adverbs; wrong part of speech",
    "concept:grammar.article_the_specific": "Using the definite article the for specific or known things. when to use the; the vs no article; the with names; specific and unique things; the sun, the internet",
    "concept:grammar.articles_a_an": "Choosing between the indefinite articles a and an. when to use a and an; a or an before a vowel sound; a apple or an apple; a university; an hour",
    "concept:grammar.comparatives": "Comparative and superlative forms of adjectives. bigger than; more beautiful; the best; as as comparison; er and est endings; good better best",
    "concept:grammar.conjunctions": "Joining words and clauses with conjunctions such as and, but, because, although, so. how to use because; but vs however; so vs because; linking words; connecting sentences",
    "concept:grammar.gerund_infinitive": "Choosing between the gerund (-ing) and the infinitive (to + verb) after verbs. enjoy doing or to do; stop to or stopping; want to go; verb patterns; -ing or to",
    "concept:grammar.passive_voice": "The passive voice with be plus past participle. the book was written by; active vs passive; when to use passive; made by; was done",
    "concept:grammar.past_simple": "The past simple tense of regular and irregular verbs. went or goed; ed endings; irregular verbs; yesterday I walked; did and didn't; talk about finished past actions",
    "concept:grammar.phrasal_verbs_common": "Common phrasal verbs, a verb plus a particle such as get up, look for, give up. meaning of look after; phrasal verbs; verb with up or out or off; separable phrasal verbs",
    "concept:grammar.plural_nouns": "Plural forms of nouns. add s or es; irregular plurals like children and men; countable nouns; one or many; mouse and mice; how to make plural",
    "concept:grammar.possessive_s": "The possessive 's showing ownership. Tom's book; apostrophe s; its vs it's; the teacher's or teachers'; whose is this; possession with apostrophe",
    "concept:grammar.subject_verb_agreement": "Agreement between subject and verb. he go or he goes; third person singular s; is or are; singular and plural subjects; does vs do; everyone is or are",
    "concept:grammar.word_order": "Word order in English sentences and questions. subject verb object; adjective before noun; question word order; where does the adverb go; why is the order wrong; sentence structure",
}


def question_wanted(state: Mapping[str, Any]) -> bool:
    return state.get("diagnosis_intent") in QUESTION_INTENTS or not state.get("diagnosis_root_causes")


def pick_concept_with_source(
    state: Mapping[str, Any], question_hit: tuple[str, float, float] | None = None
) -> tuple[str, str]:
    """Only the closed set may key a card: the first KG seed is often a one-off Q&A node."""
    closed = card_concepts()
    for cid in state.get("diagnosis_root_causes") or []:
        if isinstance(cid, str) and cid in closed:
            return cid, "root_cause"
    if question_hit and question_hit[0] in closed and question_wanted(state):
        return question_hit[0], "question"
    for cid in state.get("kg_seed_concepts") or []:
        if isinstance(cid, str) and cid in closed:
            return cid, "seed"
    return "", "none"


def pick_concept(state: Mapping[str, Any]) -> str:
    return pick_concept_with_source(state)[0]


def description_text(concept_id: str) -> str:
    return CARD_CONCEPT_DESCRIPTIONS[concept_id]


def rank_vector(vec: Any, matrix: Any, ids: list[str]) -> tuple[str, float, float]:
    """(top-1 id, its cosine, margin over the runner-up); both sides are L2-normalised here."""
    import numpy as np

    q = np.asarray(vec, dtype=np.float32)
    q = q / (np.linalg.norm(q) or 1.0)
    m = np.asarray(matrix, dtype=np.float32)
    m = m / np.clip(np.linalg.norm(m, axis=1, keepdims=True), 1e-9, None)
    sims = m @ q
    order = np.argsort(-sims)
    top, second = float(sims[order[0]]), float(sims[order[1]]) if len(order) > 1 else 0.0
    return ids[int(order[0])], top, top - second


_desc_matrix: "tuple[list[str], Any] | None" = None
_desc_task: "asyncio.Task[tuple[list[str], Any] | None] | None" = None


def _live_embedder() -> Any:
    """The embedder chat retrieval already loaded; None until that singleton exists (never builds it)."""
    from api.services.trace_cag import retrieve

    service = getattr(retrieve, "_retrieval_v3_instance", None)
    return getattr(service, "embedder", None)


class BadMatrix(RuntimeError):
    pass


def _embed_descriptions(embedder: Any) -> "tuple[list[str], Any] | None":
    """None when the embedder is in hash-fallback mode; BadMatrix when the matrix does not reproduce itself."""
    import numpy as np

    ids = sorted(CARD_CONCEPT_DESCRIPTIONS)
    matrix = embedder.embed_texts([description_text(i) for i in ids], allow_cloud=False)
    if getattr(embedder, "_fallback_mode", False):
        return None
    probe = np.asarray(embedder.embed_texts([description_text(ids[0])], allow_cloud=False)[0], dtype=np.float32)
    row = np.asarray(matrix[0], dtype=np.float32)
    cos = float(probe @ row / ((np.linalg.norm(probe) * np.linalg.norm(row)) or 1.0))
    if not np.isfinite(cos) or cos < MATRIX_SELF_CHECK_MIN_COS:
        raise BadMatrix(f"description row 0 re-embeds with cosine {cos:.3f}")
    return ids, matrix


async def _description_matrix(embedder: Any) -> "tuple[list[str], Any] | None":
    """Computed once off the loop; a caller that times out leaves the shielded task running for the next turn.

    A matrix that fails its self-check is discarded so the next turn rebuilds it.
    """
    global _desc_matrix, _desc_task
    if _desc_matrix is not None:
        return _desc_matrix
    if _desc_task is None:
        _desc_task = asyncio.ensure_future(asyncio.to_thread(_embed_descriptions, embedder))
    task = _desc_task
    try:
        result = await asyncio.shield(task)
    except Exception:
        if _desc_task is task:
            _desc_task = None
        raise
    if result is None:
        # A warm-up that ran while the model was still loading saw the hash fallback; caching that None
        # disabled the mapper for the life of the process, so let the next turn try again.
        if _desc_task is task:
            _desc_task = None
        return None
    _desc_matrix = result
    return result


def reset_question_cache() -> None:
    global _desc_matrix, _desc_task
    _desc_matrix, _desc_task = None, None


@dataclasses.dataclass(frozen=True)
class MapOutcome:
    hit: tuple[str, float, float] | None
    reason: str
    top: str | None = None
    sim: float | None = None
    margin: float | None = None
    vec_source: str | None = None
    flags: tuple[str, ...] = ()


def vector_problem(vec: Any, dim: int) -> str | None:
    import numpy as np

    try:
        arr = np.asarray(vec, dtype=np.float32)
    except (TypeError, ValueError):
        return "not numeric"
    if arr.ndim != 1 or arr.shape[0] != dim:
        return f"shape {arr.shape} vs dim {dim}"
    return None if bool(np.isfinite(arr).all()) and float(np.linalg.norm(arr)) > 0 else "not finite or zero"


async def map_question(user_input: str, query_vec: Any = None) -> MapOutcome:
    """Rank the closed concepts for a question; reuses `query_vec` when retrieval already embedded it."""
    text = " ".join(str(user_input or "").split())[:QUESTION_MAX_CHARS]
    embedder = _live_embedder()
    if len(text) < 3:
        return MapOutcome(None, "mapper_unavailable", flags=("short_text",))
    if embedder is None:
        return MapOutcome(None, "mapper_unavailable", flags=("no_embedder",))
    try:
        cached = await _description_matrix(embedder)
    except BadMatrix as exc:
        logger.warning("[concept_cards] %s", exc)
        return MapOutcome(None, "mapper_bad_matrix")
    if cached is None:
        return MapOutcome(None, "mapper_unavailable", flags=("matrix_none", "fallback_mode" if getattr(embedder, "_fallback_mode", False) else "no_fallback_flag"))
    flags: list[str] = []
    source = "retrieval"
    vec = query_vec
    if vec is not None:
        problem = vector_problem(vec, int(cached[1].shape[1]))
        if problem:
            logger.warning("[concept_cards] retrieval query vector rejected: %s", problem)
            flags.append("mapper_bad_vector")
            vec = None
    if vec is None:
        source = "thread"
        vec = await asyncio.to_thread(embedder.embed_text, text, allow_cloud=False)
        if vector_problem(vec, int(cached[1].shape[1])):
            return MapOutcome(None, "mapper_bad_vector", vec_source=source, flags=tuple(flags + ["mapper_bad_vector"]))
    if getattr(embedder, "_fallback_mode", False):
        return MapOutcome(None, "mapper_unavailable", vec_source=source, flags=tuple(flags + ["fallback_after_embed"]))
    top, sim, margin = rank_vector(vec, cached[1], cached[0])
    ok = sim >= QUESTION_SIM_MIN and margin >= QUESTION_MARGIN_MIN
    return MapOutcome((top, sim, margin) if ok else None, "ok" if ok else "no_concept",
                      top, round(sim, 4), round(margin, 4), source, tuple(flags))


async def rank_question(user_input: str, query_vec: Any = None) -> tuple[str, float, float] | None:
    out = await map_question(user_input, query_vec)
    return (out.top, out.sim, out.margin) if out.top is not None else None


async def question_concept(user_input: str, query_vec: Any = None) -> tuple[str, float, float] | None:
    """Map a learner's question to a closed-set concept, only when clearly nearest."""
    return (await map_question(user_input, query_vec)).hit


async def _map_question(user_input: str, query_vec: Any) -> MapOutcome:
    try:
        return await asyncio.wait_for(map_question(user_input, query_vec), QUESTION_TIMEOUT_S)
    except (asyncio.TimeoutError, TimeoutError):
        return MapOutcome(None, "mapper_timeout")
    except Exception as exc:
        logger.debug("[concept_cards] question mapping failed: %s", exc)
        return MapOutcome(None, "mapper_error")


def schedule_description_warmup(embedder: Any) -> None:
    """Fire and forget when the retrieval singleton appears; can never fail startup or a turn."""
    try:
        async def warm() -> None:
            try:
                await _description_matrix(embedder)
            except Exception as exc:
                logger.debug("[concept_cards] description warm-up failed: %s", exc)

        asyncio.ensure_future(warm())
    except Exception as exc:
        logger.debug("[concept_cards] warm-up not scheduled: %s", exc)


def _kg_version() -> str:
    from api.services.kg_service_v3 import get_kg_service

    return get_kg_service().get_kg_content_version()


def _cache_get(key: str) -> tuple[bool, dict[str, Any] | None]:
    entry = _cache.get(key)
    ttl = APPROVED_RECHECK_S if entry and (entry[1] or {}).get("status") == "approved" else CACHE_TTL_S
    if entry is None or time.monotonic() - entry[0] > ttl:
        _cache.pop(key, None)
        return False, None
    _cache.move_to_end(key)
    return True, entry[1]


def _cache_put(key: str, doc: dict[str, Any] | None) -> None:
    _cache[key] = (time.monotonic(), doc)
    _cache.move_to_end(key)
    while len(_cache) > CACHE_MAX_ENTRIES:
        _cache.popitem(last=False)


def clear_cache() -> None:
    _cache.clear()


async def _fetch(key: str) -> dict[str, Any] | None:
    from api.core.database import mongodb_manager

    return await mongodb_manager.db[COLLECTION].find_one({"_id": key})


async def lookup_card(
    concept_id: str,
    level: str,
    native_language: str | None,
    state_row: Mapping[str, Any] | None,
    kg_version: str,
    policy_version: str = CARD_POLICY_VERSION,
    concept_source: str = "root_cause",
    question_sim: float | None = None,
    diagnostics: Mapping[str, Any] | None = None,
) -> CardLookup:
    """Never raises; a store error or a 50 ms overrun is a miss."""
    band = mastery_band(state_row)
    key = card_key(concept_id, level, card_lang(native_language), band, kg_version, policy_version)

    def result(doc: dict[str, Any] | None, reason: str) -> CardLookup:
        exists = doc is not None
        approved = exists and doc.get("status") == "approved"
        return CardLookup(
            hit=bool(approved),
            card=doc if approved else None,
            key=key,
            band=band,
            reason="approved" if approved else (f"status_{doc.get('status')}" if exists else reason),
            concept_id=concept_id,
            would_hit_any_status=exists,
            concept_source=concept_source,
            question_sim=question_sim,
            **(diagnostics or {}),
        )

    try:
        cached, doc = _cache_get(key)
        if not cached:
            doc = await asyncio.wait_for(_fetch(key), timeout=LOOKUP_TIMEOUT_S)
            _cache_put(key, doc)
        return result(doc, "no_card")
    except (asyncio.TimeoutError, TimeoutError):
        return result(None, "timeout")
    except Exception as exc:
        logger.debug("[concept_cards] lookup failed: %s", exc)
        return result(None, "error")


@dataclass(frozen=True)
class ConceptChoice:
    concept_id: str
    source: str
    mapped: MapOutcome | None

    @property
    def question_sim(self) -> float | None:
        hit = self.mapped.hit if self.mapped else None
        return round(hit[1], 4) if hit and self.source == "question" else None


async def choose_concept(state: Mapping[str, Any], query_vec: Any = None) -> ConceptChoice:
    """The concept a turn keys its card on; `mapped` is None when the question mapper did not run."""
    mapped = None
    if question_wanted(state) and not any(c in card_concepts() for c in state.get("diagnosis_root_causes") or []):
        mapped = await _map_question(str(state.get("user_input") or ""), query_vec)
    concept_id, source = pick_concept_with_source(state, mapped.hit if mapped else None)
    return ConceptChoice(concept_id, source, mapped)


async def lookup_for_state(state: Mapping[str, Any], query_vec: Any = None) -> CardLookup | None:
    """None only when the lookup could not even start; a turn with no closed-set concept is a counted miss.

    Runs after retrieval, so the loop is free and `query_vec` is the embedding retrieval already made.
    """
    started = time.monotonic()

    def timed(result: CardLookup) -> CardLookup:
        return dataclasses.replace(result, lookup_ms=round((time.monotonic() - started) * 1000, 1))

    try:
        choice = await choose_concept(state, query_vec)
        mapped = choice.mapped or MapOutcome(None, "no_concept")
        diag = dict(map_top=mapped.top, map_sim=mapped.sim, map_margin=mapped.margin,
                    map_vec_source=mapped.vec_source, map_flags=mapped.flags,
                    map_reason=choice.mapped.reason if choice.mapped else None)
        concept_id, source = choice.concept_id, choice.source
        if not concept_id:
            return timed(CardLookup(hit=False, card=None, key="", band="", reason=mapped.reason,
                                    concept_source="none", **diag))
        profile = state.get("learner_profile") or {}
        rows = state.get("learner_concept_states") or {}
        return timed(await lookup_card(
            concept_id,
            str(profile.get("level") or "B1"),
            profile.get("native_language"),
            rows.get(concept_id),
            _kg_version(),
            concept_source=source,
            question_sim=choice.question_sim,
            diagnostics=diag,
        ))
    except Exception as exc:
        logger.debug("[concept_cards] state lookup failed: %s", exc)
        return None


def render_card_context(card: Mapping[str, Any], top_evidence: list[Mapping[str, Any]] | None = None) -> str:
    """The card, then up to MAX_SERVED_EVIDENCE internal passages: the learner's question may not be about the card's concept."""
    parts = [f"[CONCEPT_CARD:{card.get('concept_id', '')}:{card.get('band', '')}]", str(card.get("body") or "").strip()]
    rule = str(card.get("rule") or "").strip()
    if rule:
        parts.append(f"Rule: {rule}")
    note = str(card.get("vi_note") or "").strip()
    if note:
        parts.append(f"Note for Vietnamese speakers: {note}")
    errors = [str(e).strip() for e in (card.get("common_errors") or []) if str(e).strip()][:3]
    if errors:
        parts.append("Common errors: " + "; ".join(errors))
    quiz = card.get("quiz") or {}
    if quiz.get("q"):
        parts.append(f"Check question: {quiz['q']}")
    extra = [
        str(item.get("text") or "").strip()
        for item in (top_evidence or [])
        if not item.get("is_external")
    ]
    parts.extend([t for t in extra if t][:MAX_SERVED_EVIDENCE])
    return "\n".join(p for p in parts if p).strip()
