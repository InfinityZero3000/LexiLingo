"""
TraceCAG Node Functions - Enhanced with ModelGateway

Each node uses ModelGateway for:
1. Lazy loading: Models load on first use
2. Smart routing: Automatic model selection
3. Memory management: Auto unload idle models
4. Unified interface: Single gateway for all AI operations

Pipeline Flow:
INPUT → KG_EXPAND → DIAGNOSE → RETRIEVE → GENERATE → [VIETNAMESE] → [TTS] → END
"""

import asyncio
import logging
import os
import re
import json
import math
import time
import unicodedata
from typing import Dict, Any, List, Optional, Sequence

from api.core.groq_key_pool import resolve_groq_model
from api.core.groq_endpoint import groq_chat_url
from api.core.config import settings
from api.services.trace_cag.state import DIAGNOSIS_INTENTS, TraceCAGState, DiagnosisError
from api.services.lexi_memory import clean_facts
from api.services.trace_cag.evaluation_agent import EvaluationAgent
from api.services.trace_cag.dependencies import (
    dependency_record,
    stable_version_token,
)
from api.services.jit_graph_service import get_jit_graph_service

from api.services.trace_cag.bounded import LRUDict

# LLM client — httpx pooling and rate-limit throttling
from api.services.trace_cag.llm_client import (
    _qwen_no_think_messages,
    _qwen_reasoning_overrides,
    _throttled_post_json,
    estimate_chat_tokens,
    groq_chat,
    groq_key_used,
    provider_usage,
)

# PCC cache R/W helpers used by the generation path
from api.services.trace_cag.cache_keys import _detect_native_request
from api.services.trace_cag.cache_store import publish_dependency_version

# Façade re-exports: graph.py imports cache_gate_node from this module, and the
# cache-gate tests reach these helpers through the nodes_v2 namespace.
from api.services.trace_cag.cache_keys import (
    prompt_profile_version,
)
from api.services.trace_cag.cache_utils import cache_gate_node  # noqa: F401

# retrieve_node / generate_node live in their own modules (Phase 4 split) —
# re-exported here so existing `from nodes_v2 import ...` call sites keep working.
from api.services.trace_cag.retrieve import retrieve_node  # noqa: F401
from api.services.trace_cag.generate import (  # noqa: F401
    build_generation_prompt,
    stream_llm_tokens,
    generate_node,
)

logger = logging.getLogger(__name__)


# ============================================================
# MODEL GATEWAY INTEGRATION
# ============================================================

_gateway_instance = None


async def get_gateway():
    """Get or initialize the ModelGateway singleton"""
    global _gateway_instance

    if _gateway_instance is None:
        from api.services.model_gateway import get_model_gateway
        _gateway_instance = get_model_gateway()

    return _gateway_instance


# ============================================================
# NODE 1: INPUT NODE
# ============================================================

_INPUT_REDIS_WARN_EVERY_SECONDS = 30.0
_input_redis_warned_at: Dict[str, float] = {}


def _input_redis_budget_seconds() -> float:
    """Longest input_node waits on Redis for the profile and history (TRACECAG_INPUT_REDIS_BUDGET_MS)."""
    try:
        return max(0.05, int(os.getenv("TRACECAG_INPUT_REDIS_BUDGET_MS", "500")) / 1000.0)
    except ValueError:
        return 0.5


def _note_input_redis_degraded(part: str, exc: Optional[BaseException]) -> None:
    """Count and (rarely) log a Redis read that input_node had to give up on.

    These failures used to be swallowed: the turn ran with no history and no profile and nothing
    was logged or counted. A connection-pool limit hits the same path.
    """
    try:
        from api.services.telemetry import get_telemetry

        telemetry = get_telemetry()
        telemetry.increment_counter("tracecag_input_redis_degraded_total")
        telemetry.record_metric("tracecag_input_redis_degraded", 1, unit="count", tags={"part": part})
    except Exception:
        pass
    now = time.monotonic()
    if now - _input_redis_warned_at.get(part, -1e9) >= _INPUT_REDIS_WARN_EVERY_SECONDS:
        _input_redis_warned_at[part] = now
        logger.warning("[input_node] Redis %s read failed, continuing without it: %s", part, exc or "budget exceeded")



_NON_PEDAGOGICAL_ERROR_TYPES = frozenset({"punctuation", "capitalization", "punct"})


def _same_text(a: Any, b: Any) -> bool:
    """True when two phrases differ only by case, quotes, punctuation or spacing."""
    def norm(x: Any) -> str:
        s = unicodedata.normalize("NFKC", str(x or "")).casefold()
        return " ".join(re.sub(r"[^\w\s]", " ", s).split())
    return norm(a) == norm(b)


def is_pedagogical_error(span: Any, correction: Any, error_type: Any) -> bool:
    """True when a diagnosis item is a real language mistake worth showing a learner."""
    if not str(span or "").strip():
        return False
    if _same_text(span, correction):
        return False
    if normalize_diagnosis_label(error_type) in _NON_PEDAGOGICAL_ERROR_TYPES:
        return False
    return True


def _diagnosis_intent(value: Any) -> str:
    """A model's JSON can hold any text here, and turn metrics store this field."""
    intent = value.strip().lower() if isinstance(value, str) else ""
    return intent if intent in DIAGNOSIS_INTENTS else "correct"


def _unit_score(value: Any, default: float) -> float:
    """A model's JSON can hold null, text or NaN here, and the router compares this number."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, 0.0), 1.0) if math.isfinite(number) else default


async def input_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Parse and validate user input, load learner context.
    
    Responsibilities:
    - Validate input text
    - Load learner profile from Redis
    - Load conversation history
    - Set initial metadata
    """
    user_input = state.get("user_input", "")
    logger.info("[input_node] Processing %d chars", len(user_input))
    start_time = time.time()
    
    try:
        # Learner-state versioning is independent from Redis. A Redis outage
        # must not silently permit reuse of a stale personalized response.
        from api.core.redis_client import LearnerProfileCache, ConversationCache, RedisClient
        import asyncio as _asyncio
        
        learner_profile = state.get("learner_profile", {"level": "B1"})
        user_id = state.get("user_id")
        session_id = state.get("session_id", "")
        epoch_result = None
        # A caller that already holds the history (lexi_chat) passes it in; reading Redis for it
        # again cost a round trip and then replaced it, or emptied it when Redis was down.
        history_supplied = bool(state.get("conversation_history_supplied"))
        conversation_history = list(state.get("conversation_history") or []) if history_supplied else []

        async def _get_learner_epoch():
            if not user_id or settings.LEARNER_STATE_MODE == "off":
                return None
            from api.clients.learner_state_client import read_learner_state

            return await read_learner_state(str(user_id), [])

        epoch_task = _asyncio.create_task(_get_learner_epoch())

        profile_read = {"failed": False}

        async def _read_redis():
            redis_client = await RedisClient.get_instance()

            # Fetch profile and history concurrently.
            async def _get_profile():
                if user_id:
                    try:
                        profile_cache = LearnerProfileCache(redis_client)
                        return await profile_cache.get_profile(user_id)
                    except Exception as exc:
                        _note_input_redis_degraded("profile", exc)
                        profile_read["failed"] = True
                        return None
                return None

            async def _get_history():
                if session_id and not history_supplied:
                    try:
                        conv_cache = ConversationCache(redis_client)
                        return await conv_cache.get_history(session_id)
                    except Exception as exc:
                        _note_input_redis_degraded("history", exc)
                        return None
                return None

            return await _asyncio.gather(_get_profile(), _get_history())

        try:
            if RedisClient._benchmark_redis_disabled():
                raise RuntimeError("Redis disabled for benchmark")

            # Redis normally answers in about a millisecond. RedisClient retries a failed command
            # up to 10 times with growing sleeps and a 5 s socket timeout, so without this budget
            # a sick Redis stalled the whole turn for many seconds before the LLM was even called.
            try:
                cached_profile, fetched_history = await _asyncio.wait_for(
                    _read_redis(), timeout=_input_redis_budget_seconds()
                )
            except (_asyncio.TimeoutError, TimeoutError):
                cached_profile, fetched_history = None, None
                _note_input_redis_degraded("budget", None)
                profile_read["failed"] = True
            if cached_profile:
                learner_profile = {**cached_profile, **learner_profile}
            if not history_supplied:
                conversation_history = fetched_history or []

        except Exception as e:
            if RedisClient._benchmark_redis_disabled():
                logger.debug(f"Redis unavailable: {e}")
            else:
                logger.warning(f"Redis unavailable: {e}")

        learner_state_update: Dict[str, Any] = {}
        try:
            epoch_result = await epoch_task
            if epoch_result is not None:
                learner_profile["_learner_state_available"] = not epoch_result.degraded
                if not epoch_result.degraded:
                    learner_profile["_learner_state_epoch"] = epoch_result.state_epoch
                    if epoch_result.goal:
                        learner_profile["goal"] = epoch_result.goal
                    if epoch_result.interest:
                        learner_profile["interest"] = epoch_result.interest
                learner_state_update = {
                    "learner_state_epoch": epoch_result.state_epoch,
                    "learner_state_degraded": epoch_result.degraded,
                    "learner_state_reason": epoch_result.reason,
                }
        except Exception as e:
            logger.warning("Learner-state epoch unavailable: %s", e)
            if user_id and settings.LEARNER_STATE_MODE != "off":
                learner_profile["_learner_state_available"] = False
                learner_state_update = {
                    "learner_state_degraded": True,
                    "learner_state_reason": "unexpected_error",
                }
    
        latency_ms = int((time.time() - start_time) * 1000)
        benchmark = bool(state.get("benchmark_metadata"))
        if user_id and not benchmark:
            profile_version = prompt_profile_version(learner_profile)
            learner_profile["_profile_version"] = profile_version
        else:
            profile_version = str(learner_profile.get("_learner_state_epoch") or "")
            if not profile_version:
                profile_version = stable_version_token(learner_profile, prefix="profile")
        profile_key = f"learner:{user_id or 'anonymous'}:profile"
        if user_id and not benchmark and _may_publish_profile(str(user_id), learner_profile, epoch_result, profile_read["failed"]):
            try:
                # The in-memory token moves before the first await, so a slow Redis cannot leave a stale answer servable.
                await _asyncio.wait_for(
                    publish_dependency_version(profile_key, profile_version),
                    timeout=_input_redis_budget_seconds(),
                )
            except (_asyncio.TimeoutError, TimeoutError):
                _note_input_redis_degraded("invalidate", None)

        return {
            "learner_profile": learner_profile,
            "conversation_history": conversation_history,
            "native_explanation_requested": _detect_native_request(user_input),
            "models_used": ["redis_cache"],
            "latency_ms": latency_ms,
            "dependency_events": [dependency_record(
                profile_key,
                "learner",
                profile_version,
                "learner-state" if epoch_result is not None else "request-profile",
            )],
            **learner_state_update,
        }
        
    except Exception as e:
        logger.error(f"[input_node] Error: {e}")
        return {"error": str(e)}



# ============================================================
# NODE 2: KNOWLEDGE GRAPH EXPANSION
# ============================================================

GRAMMAR_SEED_PATTERNS: Dict[str, str] = {
    # ── Subject-verb agreement ────────────────────────────────
    r"\bi goes\b": "concept:grammar.subject_verb_agreement",
    r"\b(you|we|they)\s+goes\b": "concept:grammar.subject_verb_agreement",
    r"\bhe go\b|\bshe go\b|\bit go\b": "concept:grammar.third_person_s",
    r"\bhe don't\b|\bshe don't\b|\bit don't\b": "concept:grammar.third_person_s",

    # ── Past tense errors ─────────────────────────────────────
    r"\byesterday\b.*\b(go|want|need|come|eat|buy|see)\b": "concept:grammar.past_time_markers",
    r"\blast (week|night|month|year).*\b(go|have|is|are)\b": "concept:grammar.past_simple",
    r"\bhave went\b|\bhas went\b|\bhave came\b|\bhas came\b": "concept:grammar.present_perfect",
    r"\bdid.*\b(went|came|saw|ate|ran|made|took)\b": "concept:grammar.past_simple",

    # ── Comparatives / superlatives ───────────────────────────
    r"\bmore better\b|\bmore worse\b|\bmore faster\b": "concept:grammar.comparatives",
    r"\bthe most best\b|\bthe most biggest\b|\bmore than more\b": "concept:grammar.superlatives",

    # ── Article errors (Vietnamese learner patterns) ──────────
    r"\ba apple\b|\ba elephant\b|\ba hour\b|\ba umbrella\b": "concept:grammar.articles_a_an",
    r"\bgo to school\b|\bgo to hospital\b|\bgo to market\b": "concept:error.article_omission",

    # ── Preposition errors ────────────────────────────────────
    r"\bgo to home\b|\barrived to\b|\bmarried with\b|\blisten\s+music\b": "concept:error.preposition_confusion",
    r"\bdepend of\b|\binterested of\b|\bat monday\b|\bin the night\b|\bon the morning\b": "concept:error.preposition_confusion",

    # ── Word order errors (Vietnamese SVO influence) ──────────
    r"\bI very (like|love|enjoy|want|hate)\b": "concept:error.word_order_svo",
    r"\balways I\b|\bnever I\b|\busually I\b|\bsometimes I (go|eat|like)\b": "concept:grammar.adverbs_frequency",

    # ── Modal errors ──────────────────────────────────────────
    r"\bcan to\b|\bshould to\b|\bmust to\b|\bwill to\b|\bwould to\b": "concept:grammar.modal_can_could",
    r"\bcan could\b|\bshould must\b": "concept:grammar.modal_must_should",

    # ── Continuous tense errors ───────────────────────────────
    r"\bI am go\b|\bhe is eat\b|\bshe is sleep\b|\bwe are go\b": "concept:grammar.present_continuous",
    r"\b(am|is|are)\s+\w+(?<!ing)\s+(now|currently|at the moment)\b": "concept:grammar.present_continuous",

    # ── Perfect continuous ────────────────────────────────────
    r"\bhave been (working|studying|living|waiting|doing|learning)\b": "concept:grammar.present_perfect_continuous",

    # ── Gerund / infinitive confusion ─────────────────────────
    r"\benjoy to\b|\bfinish to\b|\bavoid to\b|\bkeep to\b|\bconsider to\b": "concept:grammar.gerund_infinitive",
    r"\bwant (going|eating|sleeping|coming)\b|\bneed (going|coming)\b": "concept:grammar.gerund_infinitive",

    # ── Missing auxiliary (questions) ─────────────────────────
    r"\byou like\?\s*$|\bhe like\?\s*$|\bshe like\?\s*$|\byou know\?\s*$": "concept:error.missing_auxiliary",

    # ── Conditional errors ────────────────────────────────────
    r"\bif.*\bwill come\b|\bif.*\bwill be\b|\bif.*\bwill go\b": "concept:grammar.conditionals_first",
    r"\bif (I|he|she) would\b": "concept:grammar.conditionals_second",
    r"\bif (I|he|she) had\b.*\bwould have\b": "concept:grammar.conditionals_third",

    # ── Wish / regret ─────────────────────────────────────────
    r"\bi wish (I|he|she|we|they)\b|\bif only\b|\bi'd rather\b|\bwould rather\b": "concept:grammar.wish_regret",
    r"\bshould have\b|\bcould have\b|\bwould have\b": "concept:grammar.wish_regret",

    # ── Reported speech ───────────────────────────────────────
    r"\bsaid that\b|\btold (me|him|her|us|them) that\b": "concept:grammar.reported_speech",
    r"\btell to me\b|\bsay to me\b|\bhe say\b|\bshe say\b": "concept:error.tell_say_confusion",

    # ── Make vs do confusion ──────────────────────────────────
    r"\bmake homework\b|\bmake exercise\b|\bdo friends\b|\bdo a photo\b": "concept:error.make_do_confusion",

    # ── Demonstratives & question words ──────────────────────
    r"\b(what|where|when|who|why|how)\s+(do|does|is|are|was|were|did|have|has)\b": "concept:grammar.question_words",
    r"\b(this|that|these|those)\s+\w+\b": "concept:grammar.demonstratives",
    r"\bthere\s+(is|are|was|were)\b": "concept:grammar.there_is_are",

    # ── Possessives ───────────────────────────────────────────
    r"\b\w+'s\s+\w+\b": "concept:grammar.possessive_s",

    # ── Phrasal verbs ─────────────────────────────────────────
    r"\b(give up|look up|pick up|put off|run out|figure out|turn on|turn off|break down|come across)\b": "concept:grammar.phrasal_verbs_common",

    # ── Topic detection — vocabulary domains ──────────────────
    r"\b(social media|instagram|tiktok|facebook|twitter|post|hashtag|viral|trending)\b": "concept:vocab.social_media",
    r"\b(bus|train|metro|subway|taxi|flight|commute|station|platform)\b": "concept:vocab.transport",
    r"\b(happy|sad|angry|excited|nervous|scared|worried|proud|embarrassed|lonely)\b": "concept:vocab.emotions_feelings",
    r"\b(job interview|cv|resume|cover letter|salary|hired|applicant)\b": "concept:conversation.job_interview",
    r"\b(culture|tradition|custom|festival|etiquette|ceremony|heritage)\b": "concept:vocab.culture_customs",
}


def collect_seed_concepts(
    kg: Any,
    text: str,
    level: str,
    sources: Sequence[str] = ("semantic", "keyword", "regex"),
) -> List[str]:
    """Seed concepts for a turn: semantic first, then keyword, then regex rules."""
    text = text.lower()
    seed_exact = kg.get_seed_concepts_fast(text, learner_level=level) if "keyword" in sources else []
    # Semantic first. retrieve_node seeds its vector stage from
    # kg_seed_concepts[:5], and keyword overlap put five arbitrary
    # vocab.word.* concepts there while the TF-IDF seeds — which named the
    # right topic node outright — sat behind hundreds of them.
    seed_semantic = kg.semantic_seed_concepts(text, top_k=5) if "semantic" in sources else []
    seeds = list(dict.fromkeys(seed_semantic + seed_exact))
    if "regex" in sources:
        for pattern, concept in GRAMMAR_SEED_PATTERNS.items():
            if re.search(pattern, text, re.IGNORECASE) and concept not in seeds:
                seeds.append(concept)
    return seeds


def _empty_kg_result(start_time: float) -> Dict[str, Any]:
    return {
        "kg_seed_concepts": [],
        "kg_expanded_nodes": [],
        "kg_paths": [],
        "graph_update": {
            "latency_ms": int((time.time() - start_time) * 1000),
            "nodes_added": 0,
            "edges_added": 0,
        },
    }


def _traversal_off_reason(state: TraceCAGState) -> Optional[str]:
    if not settings.KG_MASTERY_TRAVERSAL:
        return "flag_off"
    if settings.LEARNER_STATE_MODE not in {"read", "primary"}:
        return "mode_off"
    if not state.get("user_id"):
        return "no_user"
    return None


async def _traversal_mastery(
    state: TraceCAGState, kg: Any, seeds: List[str], level: str
) -> Dict[str, float]:
    """Empty dict means flag-off traversal. Never raises."""
    try:
        if _traversal_off_reason(state):
            return {}
        from api.clients.learner_state_client import get_learner_state_client
        from api.services.learner_overlay import _clip

        # Learner-free walk: it only proposes which concepts to look up, so it may use the shared cache.
        candidates = await kg.expand_best_first(seeds, level, 2, 40)
        ids = list(dict.fromkeys(seeds + [n.id for n in candidates.expanded_nodes]))[:60]
        deadline = time.monotonic() + (settings.LEARNER_STATE_DEADLINE_MS / 1000.0)
        result = await get_learner_state_client().batch_get(
            str(state["user_id"]), ids, deadline=deadline
        )
        if result.degraded:
            return {}
        mastery = {
            cid: _clip(item.get("mastery_probability"), -1.0)
            for cid, item in result.states.items()
            if item.get("mastery_probability") is not None
        }
        return {cid: m for cid, m in mastery.items() if m >= 0.0}
    except Exception as exc:
        logger.warning("[kg_expand_node] mastery traversal unavailable: %s", exc)
        return {}


def _concept_level(known: Any, concept_id: str) -> str:
    meta = known.get(concept_id) if isinstance(known, dict) else None
    level = meta.get("level") if isinstance(meta, dict) else ""
    return level if isinstance(level, str) else ""


async def kg_expand_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Level-aware best-first KG expansion (paper Alg. 4).

    Phase 1: Seed concept matching (keyword + regex patterns)
    Phase 2: Best-first expansion with PedWeight priority queue
    """
    logger.info("[kg_expand_node] Expanding knowledge graph (best-first)...")
    start_time = time.time()

    if not settings.KG_ENABLED:
        return _empty_kg_result(start_time)

    try:
        from api.services.kg_service_v3 import get_kg_service

        kg = get_kg_service()
        learner_level = state.get("learner_profile", {}).get("level", "B1")

        # ── Phase 1: Seed concept matching ──────
        # Pure CPU (about 30 ms a turn on a laptop): on a thread, so diagnose_node's Groq call starts at once.
        seed_concepts = await asyncio.to_thread(
            collect_seed_concepts, kg, state.get("user_input", ""), learner_level
        )
        # Caller-supplied seeds (topic, exercise) only steer expansion when the turn names nothing itself.
        # They are never returned as kg_seed_concepts: the observation spool grades those as this turn's evidence.
        expansion_seeds = seed_concepts or list(state.get("kg_seed_concepts") or [])

        # ── Phase 2: Level-aware best-first expansion ────────────────
        expanded_nodes = []
        paths = []
        mastery: Dict[str, float] = {}

        if expansion_seeds and settings.KG_EXPANSION_ENABLED:
            mastery = await _traversal_mastery(state, kg, expansion_seeds, learner_level)
            kg_result = await kg.expand_best_first(
                seed_nodes=expansion_seeds,
                learner_level=learner_level,
                max_hops=2,
                max_nodes=10,
                mastery=mastery or None,
            )
            # Not in the node's properties: those are the payload of the shared Redis subgraph cache, whose format is pinned.
            try:
                known = kg.get_concepts()
            except Exception:   # a label is decoration: it must never cost the expansion
                known = {}
            expanded_nodes = [
                {
                    "id": n.id,
                    "relation": n.properties.get("relation", n.type),
                    "title": n.properties.get("title", ""),
                    "keywords": n.properties.get("keywords", ""),
                    "level": _concept_level(known, n.id),
                    "depth": int(n.properties.get("depth", 1) or 1),
                }
                for n in kg_result.expanded_nodes
            ]
            paths = [
                {
                    "from_id": p.nodes[0] if len(p.nodes) > 0 else "",
                    "to_id": p.nodes[1] if len(p.nodes) > 1 else "",
                    "hops": len(p.edges),
                }
                for p in kg_result.paths
            ]

        latency_ms = int((time.time() - start_time) * 1000)
        logger.info(f"[kg_expand_node] Found {len(seed_concepts)} seed, {len(expanded_nodes)} expanded (level={learner_level})")

        graph_update: Dict[str, Any] = {
            "latency_ms": latency_ms,
            "nodes_added": len(seed_concepts) + len(expanded_nodes),
            "edges_added": len(paths),
        }
        if settings.KG_MASTERY_TRAVERSAL:
            graph_update.update(
                personalised=bool(mastery),
                n_states=len(mastery),
                reason=_traversal_off_reason(state)
                or ("expansion_off" if not settings.KG_EXPANSION_ENABLED else "ok" if mastery else "no_states"),
            )

        return {
            "kg_seed_concepts": seed_concepts,
            "kg_expanded_nodes": expanded_nodes,
            "kg_paths": paths,
            "graph_update": graph_update,
            "models_used": ["kuzu_kg_bestfirst"],
            "dependency_events": [dependency_record(
                "kg:tracecag:main", "kg", kg.get_kg_content_version(), "kuzu"
            )],
        }

    except Exception as e:
        logger.error(f"[kg_expand_node] Error: {e}")
        return _empty_kg_result(start_time)


# ============================================================
# NODE 3: DIAGNOSIS (AI-POWERED via ModelGateway)
# ============================================================

# Frozen copy of model-development/benchmark/data/diagnosis_label_map.json (docs/TRACE_CAG.md 5.7.8);
# a test pins both the file hash and this copy, so change neither alone.
DIAGNOSIS_LABELS: Dict[str, Optional[str]] = {
    "article_missing": "concept:error.article_omission",
    "article_a_an": "concept:grammar.articles_a_an",
    "article_the": "concept:grammar.article_the_specific",
    "preposition": "concept:error.preposition_confusion",
    "subject_verb_agreement": "concept:grammar.subject_verb_agreement",
    "verb_tense": "concept:error.tense_confusion",
    "verb_form": "concept:grammar.gerund_infinitive",
    "irregular_verb": "concept:grammar.past_simple",
    "missing_auxiliary": "concept:error.missing_auxiliary",
    "missing_be": "concept:error.missing_copula",
    "passive_voice": "concept:grammar.passive_voice",
    "noun_number": "concept:grammar.plural_nouns",
    "possessive": "concept:grammar.possessive_s",
    "pronoun_case": "concept:error.object_pronoun",
    "pronoun_missing": "concept:error.subject_pronoun_drop",
    "word_order": "concept:grammar.word_order",
    "word_form": "concept:error.wrong_word_form",
    "comparison": "concept:grammar.comparatives",
    "conjunction": "concept:grammar.conjunctions",
    "particle": "concept:grammar.phrasal_verbs_common",
    "spelling": None,
    "punctuation": None,
    "word_choice": None,
    "other": None,
}
DIAGNOSIS_LABEL_ALIASES: Dict[str, str] = {
    "tense": "verb_tense",
    "article": "article_a_an",
    "plural": "noun_number",
}
DIAGNOSIS_RULE_ID_FIXES: Dict[str, str] = {
    "concept:grammar.article": "concept:grammar.articles_a_an",
    "concept:grammar.past_tense": "concept:grammar.past_simple",
}

_CLOSED_TYPE_LINE = '            "type": "exactly one label from TYPES",'
_CLOSED_TYPES_LINE = "TYPES: " + ", ".join(DIAGNOSIS_LABELS)
_TYPE_LINE_RE = re.compile(r'^ {12}"type": "error_type \(grammar, spelling, vocabulary, etc\.\)",$', re.M)

# What diagnose_node mapped before the bridge: free-text type -> id, 3 of 5 ids not in the graph.
_LEGACY_CONCEPT_MAP: Dict[str, str] = {
    "subject_verb_agreement": "concept:grammar.subject_verb_agreement",
    "tense": "concept:grammar.tenses",
    "article": "concept:grammar.articles",
    "preposition": "concept:grammar.prepositions",
    "plural": "concept:grammar.plural_nouns",
}


def normalize_diagnosis_label(raw: Any) -> str:
    return re.sub(r"[ \-/]+", "_", unicodedata.normalize("NFKC", raw).lower().strip()) if isinstance(raw, str) else ""


def root_causes_for(errors: Sequence[Dict[str, Any]], mode: str = "off") -> List[str]:
    if mode == "off":
        return [_LEGACY_CONCEPT_MAP[t] for t in (e.get("type", "").lower() for e in errors) if t in _LEGACY_CONCEPT_MAP]
    out: List[str] = []
    for e in errors:
        label = normalize_diagnosis_label(e.get("type"))
        concept = DIAGNOSIS_LABELS.get(DIAGNOSIS_LABEL_ALIASES.get(label, label))
        if concept and concept not in out:
            out.append(concept)
    return out


def count_invalid_labels(errors: Sequence[Dict[str, Any]]) -> int:
    return sum(1 for e in errors if normalize_diagnosis_label(e.get("type")) not in DIAGNOSIS_LABELS)


_DIAGNOSIS_BODY = """Provide a JSON response with:
{
    "errors": [
        {
            "span": "the incorrect text",
            "type": "error_type (grammar, spelling, vocabulary, etc.)",
            "correction": "the correct text",
            "explanation": "brief explanation in simple English"
        }
    ],
    "intent": "correct|explain|practice|ask",
    "fluency_score": 0.0-1.0,
    "grammar_score": 0.0-1.0,
    "confidence": 0.0-1.0,
    "facts": {"preferred_name": "", "occupation": "", "goal": "", "interests": ""}
}

Rules for "errors": list only real mistakes (wrong grammar, spelling or word choice) that a
teacher would correct. Do NOT list wording that is merely unusual, informal, awkward or
could be said better — if the sentence is understandable and acceptable, return an empty
list. If unsure, leave it out. At most 2 errors, most important first.
Use intent "ask" when the learner is asking a question or requesting something.
Rules for "facts": fill a field only when the learner states it about THEMSELVES in this
sentence (name they want to be called, job or field of study, learning goal, interests),
copying their exact words. Otherwise leave it empty. Never guess or infer."""


def _closed_body() -> str:
    # Rewritten on the static template only: learner text is never in the string this guard inspects.
    if len(_TYPE_LINE_RE.findall(_DIAGNOSIS_BODY)) != 1 or _DIAGNOSIS_BODY.count('Rules for "errors"') != 1:
        raise RuntimeError("diagnosis prompt no longer matches the frozen label map")
    body = _TYPE_LINE_RE.sub(lambda _: _CLOSED_TYPE_LINE, _DIAGNOSIS_BODY, count=1)
    return body.replace('Rules for "errors"', _CLOSED_TYPES_LINE + '\nRules for "errors"', 1)


_ENGLISH_EXPLANATION_LINE = '"explanation": "brief explanation in simple English"'


def _explanation_line(explanation_language: str) -> str:
    # Language names come from iso_to_language_name (a closed set); strip anything else.
    lang = re.sub(r"[^A-Za-z ]", "", explanation_language or "").strip() or "English"
    return (
        f'"explanation": "one short sentence, at most 20 words, written in {lang}; '
        f'keep the English words or phrases in quotes"'
    )


def build_diagnosis_prompt(
    user_text: str,
    learner_level: str,
    closed: bool = False,
    explanation_language: str = "English",
) -> str:
    head = f"""Analyze this English sentence from a {learner_level} level learner:

Sentence: "{user_text}"

"""
    body = _closed_body() if closed else _DIAGNOSIS_BODY
    if (explanation_language or "English").strip().lower() != "english":
        # Applied after _closed_body() so its guard still sees only the static template.
        body = body.replace(_ENGLISH_EXPLANATION_LINE, _explanation_line(explanation_language), 1)
    return head + body


def _has_local_chat(gateway: Any) -> bool:
    """False only when the registry says the local chat model is absent (production: Ollama is off)."""
    models = getattr(gateway, "_models", None)
    return not isinstance(models, dict) or "qwen" in models


async def diagnose_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Analyze user input for grammar, fluency, intent using AI.
    
    Uses ModelGateway to:
    - Load Qwen model on-demand (lazy loading)
    - Perform comprehensive grammar analysis
    - Detect intent (correct, explain, practice)
    - Map errors to KG concepts
    
    This is the FIRST node that uses AI models.
    """
    logger.info("[diagnose_node] Diagnosing input with AI...")
    start_time = time.time()
    
    user_text = state.get("user_input", "")
    learner_profile = state.get("learner_profile", {})
    learner_level = learner_profile.get("level", "B1")
    explanation_language = learner_profile.get("explanation_language") or "English"
    benchmark_task = state.get("benchmark_task")
    # "llm": the model's diagnosis or nothing. A failed call yields no errors
    # rather than the regex fallback, and labels are always the closed set so
    # the client can name them.
    llm_only = state.get("diagnosis_policy") == "llm"
    bridge = "closed" if llm_only else settings.KG_DIAGNOSIS_BRIDGE

    if benchmark_task in {"multihop_qa", "retrieval_qa"}:
        return {
            "diagnosis_intent": "ask",
            "diagnosis_errors": [],
            "diagnosis_root_causes": [],
            "diagnosis_confidence": 1.0,
            "grammar_score": 1.0,
            "fluency_score": 1.0,
            "vocabulary_level": EvaluationAgent.estimate_vocab_level(user_text),
            "models_used": ["benchmark_bypass"],
        }

    if state.get("diagnosis_policy", "auto") == "rules":
        errors, root_causes = _rule_based_diagnosis(user_text, bridge)
        error_count = len(errors)
        confidence = 0.9 if error_count == 0 else (0.75 if error_count <= 2 else 0.65)
        grammar_score = 0.95 if error_count == 0 else 0.7
        fluency_score = 0.9 if error_count == 0 else 0.75
        return {
            "diagnosis_intent": "correct",
            "diagnosis_errors": errors,
            "diagnosis_root_causes": root_causes,
            "diagnosis_confidence": confidence,
            "grammar_score": grammar_score,
            "fluency_score": fluency_score,
            "vocabulary_level": EvaluationAgent.estimate_vocab_level(user_text),
            "models_used": ["rule_forced"],
        }
    
    try:
        gateway = await get_gateway()
        
        # Build diagnosis prompt
        diagnosis_prompt = build_diagnosis_prompt(
            user_text, learner_level, bridge == "closed", explanation_language
        )

        # Call local Qwen via ModelGateway (lazy loads if needed).
        # If local Qwen is unavailable (e.g., missing local weights), fall back
        # to Groq (Qwen3) before degrading to rules.
        # execute_task can *raise* (e.g. "Model 'qwen' not registered") instead
        # of returning {"success": False} for a genuinely unregistered/unavailable
        # model — normalize that into the same shape so the Groq-fallback branch
        # below actually runs instead of being skipped straight to rules.
        result = {"success": False}
        try:
            # Ollama is off in production, so the chat model is not registered there: not a failure to warn about.
            if _has_local_chat(gateway):
                result = await gateway.execute_task(
                    "chat",
                    {
                        "message": diagnosis_prompt,
                        "system": "You are an English grammar analyzer. Return only valid JSON.",
                        # 150 was too tight for the requested schema (errors array
                        # with span/type/correction/explanation per item plus
                        # scores) — a live run against real Groq truncated mid-
                        # object ("Expecting ',' delimiter") for a single-error
                        # sentence, silently degrading to the weaker rule-based
                        # fallback.
                        "max_tokens": 400,
                    },
                )
        except Exception as gateway_exc:
            logger.warning(f"[diagnose_node] Local gateway unavailable, trying Groq: {gateway_exc}")
            result = {"success": False, "error": str(gateway_exc)}
        
        # Parse AI response
        errors: List[DiagnosisError] = []
        root_causes: List[str] = []
        facts: Dict[str, str] = {}
        intent = "correct"
        confidence = 0.9
        grammar_score = 0.8
        fluency_score = 0.8
        
        used_model = "qwen_grammar"
        parsed = False
        graded = True
        diagnosis_usage: Dict[str, int] = {}

        if not (result.get("success") and result.get("data")):
            from api.core.groq_key_pool import get_available_groq_key, record_groq_key_usage
            groq_model = resolve_groq_model("GROQ_MODEL_DIAGNOSE", "GROQ_MODEL")
            messages = _qwen_no_think_messages(groq_model, [
                {"role": "system", "content": "You are an English grammar analyzer. Return only valid JSON."},
                {"role": "user", "content": diagnosis_prompt},
            ])
            groq_key = await get_available_groq_key(estimated_tokens=estimate_chat_tokens(messages, 400))
            if groq_key:
                try:
                    _started = time.monotonic()
                    resp = await _throttled_post_json(
                        provider="groq",
                        url=groq_chat_url(),
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        payload={
                            "model": groq_model,
                            "messages": messages,
                            "max_tokens": 400,
                            "temperature": 0.0,
                            **_qwen_reasoning_overrides(groq_model),
                        },
                        timeout=20.0,
                    )
                    if resp is not None and resp.status_code == 200:
                        data = resp.json()
                        from api.services.trace_cag.benchmark.qa_generation import _ledger_add

                        _ledger_add("diagnose", data, wall_started=_started, response=resp)
                        diagnosis_usage = provider_usage(data) or {}
                        tokens = (
                            diagnosis_usage["prompt_tokens"] + diagnosis_usage["completion_tokens"]
                            if diagnosis_usage else data.get("usage", {}).get("total_tokens", 150)
                        )
                        await record_groq_key_usage(groq_key_used(resp, groq_key), tokens)
                        content = data["choices"][0]["message"]["content"]
                        result = {"success": True, "data": content}
                        used_model = f"groq/{groq_model}"
                    else:
                        logger.warning(
                            f"[diagnose_node] Groq returned {getattr(resp, 'status_code', 'n/a')}: "
                            f"{getattr(resp, 'text', '')[:200]}"
                        )
                except Exception as e:
                    logger.warning(f"[diagnose_node] Groq fallback failed: {e}")

        if result.get("success") and result.get("data"):
            try:
                ai_response = result["data"]
                if isinstance(ai_response, str):
                    # Extract JSON from response
                    json_match = re.search(r'\{[\s\S]*\}', ai_response)
                    if json_match:
                        ai_data = json.loads(json_match.group())
                    else:
                        ai_data = {}
                else:
                    ai_data = ai_response
                if not isinstance(ai_data, dict) or not ai_data:
                    raise ValueError("no JSON object in the diagnosis")  # silence is not "no mistakes"

                # Extract errors — small fallback models sometimes hallucinate a
                # generic span (e.g. "the sentence") instead of quoting the
                # actual offending text, so drop anything that isn't really
                # part of what the user typed.
                facts = clean_facts(ai_data.get("facts"), user_text)
                for err in ai_data.get("errors", []):
                    if len(errors) >= 2:
                        break
                    span = err.get("span", "")
                    if not span or span.lower() not in user_text.lower():
                        continue
                    err_type = err.get("type", "unknown")
                    if bridge != "off" and not isinstance(err_type, str):
                        err_type = "unknown"
                    # Drop no-op corrections (differing only by punctuation/case)
                    # and pure punctuation/capitalization nitpicks.
                    if not is_pedagogical_error(span, err.get("correction", ""), err_type):
                        continue
                    errors.append(DiagnosisError(
                        span=span,
                        type=err_type,
                        correction=err.get("correction", ""),
                        explanation=err.get("explanation", ""),
                    ))

                root_causes = root_causes_for(errors, bridge)
                intent = _diagnosis_intent(ai_data.get("intent"))
                confidence = _unit_score(ai_data.get("confidence"), 0.9)
                grammar_score = _unit_score(ai_data.get("grammar_score"), 0.8)
                fluency_score = _unit_score(ai_data.get("fluency_score"), 0.8)
                parsed = True
                
            except (ValueError, TypeError, AttributeError) as e:
                logger.warning(f"[diagnose_node] Failed to parse AI response: {e}")
                # Fallback to rule-based
                facts = {}
                errors, root_causes = ([], []) if llm_only else _rule_based_diagnosis(user_text, bridge)
        else:
            # Fallback to rule-based if AI fails
            logger.warning("[diagnose_node] AI diagnosis failed, using rules")
            errors, root_causes = ([], []) if llm_only else _rule_based_diagnosis(user_text, bridge)
        
        if not parsed:
            # Ungraded, not error-free: callers must not record this turn as evidence.
            graded = False
            confidence = 0.0 if llm_only else 0.5
            used_model = "llm_unavailable" if llm_only else "rule_fallback"

        latency_ms = int((time.time() - start_time) * 1000)
        logger.info(f"[diagnose_node] Found {len(errors)} errors, intent={intent}, latency={latency_ms}ms")
        
        diagnosis = {
            "diagnosis_intent": intent,
            "diagnosis_errors": errors,
            "diagnosis_facts": facts,
            "diagnosis_root_causes": root_causes,
            "diagnosis_confidence": confidence,
            "diagnosis_graded": graded,
            "grammar_score": grammar_score,
            "fluency_score": fluency_score,
            "vocabulary_level": EvaluationAgent.estimate_vocab_level(user_text),
            "models_used": [used_model],
            "diagnosis_usage": diagnosis_usage,
        }
        if bridge == "closed" and parsed:
            diagnosis["diagnosis_label_invalid"] = count_invalid_labels(errors)
        return diagnosis
        
    except Exception as e:
        logger.error(f"[diagnose_node] Error: {e}")
        # Fallback
        errors, root_causes = ([], []) if llm_only else _rule_based_diagnosis(user_text, bridge)
        return {
            "diagnosis_intent": "correct",
            "diagnosis_errors": errors,
            "diagnosis_root_causes": root_causes,
            "diagnosis_confidence": 0.0 if llm_only else 0.5,
            "diagnosis_graded": False,
            "grammar_score": 0.7,
            "fluency_score": 0.7,
            "vocabulary_level": EvaluationAgent.estimate_vocab_level(user_text),
            "models_used": ["llm_unavailable" if llm_only else "rule_fallback"],
        }


def _rule_based_diagnosis(text: str, bridge: Optional[str] = None) -> tuple:
    """Fallback rule-based diagnosis when AI is unavailable"""
    errors = []
    root_causes = []

    rules = [
        (r"\bI goes\b", "subject_verb_agreement", "I go", "Use 'go' with 'I'"),
        (r"\bhe go\b", "third_person_s", "he goes", "Add -s for he/she/it"),
        (r"\bshe go\b", "third_person_s", "she goes", "Add -s for he/she/it"),
        (r"\byesterday I go\b", "past_tense", "yesterday I went", "Use past tense with yesterday"),
        (r"\bhave went\b", "present_perfect", "have gone", "Use past participle with have"),
        (r"\ba apple\b", "article", "an apple", "Use 'an' before vowels"),
    ]

    for pattern, err_type, correction, explanation in rules:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            errors.append(DiagnosisError(
                span=match.group(),
                type=err_type,
                correction=correction,
                explanation=explanation,
            ))
            root_causes.append(f"concept:grammar.{err_type}")

    if (bridge or settings.KG_DIAGNOSIS_BRIDGE) != "off":
        root_causes = list(dict.fromkeys(DIAGNOSIS_RULE_ID_FIXES.get(c, c) for c in root_causes))
    return errors, root_causes


# ============================================================
# PARALLEL NODE: KG_EXPAND + DIAGNOSE concurrent (paper Alg. 3+4)
# ============================================================

async def kg_diagnose_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Run kg_expand_node and diagnose_node concurrently via asyncio.gather.

    Both nodes are I/O-bound (KuzuDB and ModelGateway respectively) and read
    from the same state snapshot without conflicting writes.

    Latency improvement: max(t_kg, t_diag) instead of t_kg + t_diag.
    """
    kg_result, diag_result, jit_result = await asyncio.gather(
        kg_expand_node(state),
        diagnose_node(state),
        _jit_graph_extract_node(state),
    )
    merged: Dict[str, Any] = {}
    merged.update(kg_result or {})
    merged.update(diag_result or {})
    merged.update(jit_result or {})
    learner_update = await _load_learner_concept_overlay(state, merged)
    merged.update(learner_update)
    # Merge the accumulator list explicitly (avoid overwrite by dict.update)
    merged["models_used"] = (
        list((kg_result or {}).get("models_used", []))
        + list((diag_result or {}).get("models_used", []))
        + list((jit_result or {}).get("models_used", []))
    )
    return merged


# Highest learner epoch each user's profile version was published at; a turn that read an older one is late.
_PUBLISHED_PROFILE_EPOCH: LRUDict = LRUDict(20_000)


def _may_publish_profile(user_id: str, profile: Dict[str, Any], epoch_result: Any, profile_read_failed: bool) -> bool:
    """Publishing only deletes eagerly; the certificate's profile_epoch already refuses a changed profile.

    So a read that missed a part of the profile (learner state, the Redis profile, the learner card)
    or that is older than one already published must not publish: it would invalidate the learner's
    cache, and the next complete read would invalidate it again.
    """
    if profile_read_failed or not profile.get("_profile_complete", True):
        return False
    if settings.LEARNER_STATE_MODE != "off" and not profile.get("_learner_state_available"):
        return False
    epoch = int(getattr(epoch_result, "state_epoch", 0) or 0)
    if epoch < _PUBLISHED_PROFILE_EPOCH.get(user_id, 0):
        return False
    _PUBLISHED_PROFILE_EPOCH[user_id] = epoch
    return True


_PREREQ_CONCEPTS = 10
_PREREQ_IDS = 20


def _prerequisites_of(concept_ids: list[str]) -> tuple[dict[str, list[str]], Optional[str]]:
    """prerequisite_of sources for the first few concepts; a KG failure is a reason, never an exception."""
    if not settings.KG_ENABLED or not concept_ids:
        return {}, None
    try:
        from api.services.kg_service_v3 import get_kg_service

        return get_kg_service().get_prerequisites(concept_ids[:_PREREQ_CONCEPTS]), None
    except Exception as exc:
        logger.warning("Prerequisite lookup unavailable: %s", exc)
        return {}, "error"


async def _load_learner_concept_overlay(
    state: TraceCAGState,
    merged: Dict[str, Any],
) -> Dict[str, Any]:
    """Batch-load only concepts selected by this request's bounded KG work."""
    if settings.LEARNER_STATE_MODE == "off" or not state.get("user_id"):
        return {}
    from api.clients.learner_state_client import read_learner_state
    from api.services.learner_overlay import prerequisite_readiness

    # Root causes first: the cap below must never cut the concepts the reply's weakness hint reads.
    roots = [str(item) for item in merged.get("diagnosis_root_causes", []) if item]
    seeds = [str(item) for item in merged.get("kg_seed_concepts", []) if item]
    expanded = [
        str(item.get("id"))
        for item in merged.get("kg_expanded_nodes", [])
        if isinstance(item, dict) and item.get("id")
    ]
    primary = list(dict.fromkeys(roots + seeds + expanded))
    prereq_started = time.monotonic()
    prerequisites, prereq_reason = _prerequisites_of(primary)
    prereq_ms = (time.monotonic() - prereq_started) * 1000.0
    prereq_ids = list(
        dict.fromkeys(source for sources in prerequisites.values() for source in sources)
    )[:_PREREQ_IDS]
    # Prerequisites sit between the seeds and the expansion tail, so only the tail can fall off the cap.
    concept_ids = list(dict.fromkeys(roots + seeds + prereq_ids + expanded))[:60]
    started = time.monotonic()
    extras: Dict[str, Any] = {"prereq_reason": prereq_reason, "prereq_ms": prereq_ms}
    try:
        result = await read_learner_state(str(state["user_id"]), concept_ids)
    except Exception as exc:
        logger.warning("Learner-state overlay unavailable: %s", exc)
        return {
            "learner_concept_states": {},
            "learner_chat_errors": {},
            "learner_state_epoch": state.get("learner_profile", {}).get(
                "_learner_state_epoch", 0
            ),
            "learner_state_degraded": True,
            "learner_state_reason": "unexpected_error",
            "learner_state_latency_ms": (time.monotonic() - started) * 1000.0,
            **extras,
        }
    readiness = prerequisite_readiness(prerequisites, result.states)
    return {
        "learner_concept_states": result.states,
        "learner_chat_errors": result.chat_errors,
        "learner_state_epoch": result.state_epoch,
        "learner_state_degraded": result.degraded,
        "learner_state_reason": result.reason,
        "learner_state_latency_ms": (time.monotonic() - started) * 1000.0,
        "prerequisite_readiness": readiness,
        **extras,
    }


async def _jit_graph_extract_node(state: TraceCAGState) -> Dict[str, Any]:
    """Extract compact JIT graph payload for downstream retrieval/generation."""
    user_input = str(state.get("user_input") or "").strip()
    if not user_input:
        return {"jit_soft_graph": None, "jit_graph_meta": {}}

    try:
        service = get_jit_graph_service()
        result = await service.extract_soft_graph(user_input)
        payload = {
            "jit_soft_graph": result.get("soft_graph") or None,
            "jit_graph_meta": {
                "enabled": bool(result.get("enabled", False)),
                "model": str(result.get("model") or "jit_graph"),
                "latency_ms": float(result.get("latency_ms") or 0.0),
                "node_count": int(result.get("node_count") or 0),
                "edge_count": int(result.get("edge_count") or 0),
                "cache_hit": bool(result.get("cache_hit", False)),
            },
        }
        if result.get("enabled"):
            payload["models_used"] = [str(result.get("model") or "jit_graph")]
        return payload
    except Exception as exc:
        logger.warning("[_jit_graph_extract_node] JIT extraction skipped: %s", exc)
        return {
            "jit_soft_graph": None,
            "jit_graph_meta": {"enabled": False, "error": str(exc)},
        }

# ============================================================
# NODE 6: NATIVE LANGUAGE HINT (AI-POWERED, Lazy Load)
# ============================================================

_NATIVE_HINT_TIMEOUT_SECONDS = 4.0


async def vietnamese_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Generate a short native-language hint for the learner.

    Triggered when:
    - Learner is A1/A2 and errors are present
    - Learner explicitly requests a native-language explanation

    Strategy (in order):
    1. Qwen via ModelGateway when registered, otherwise Groq
    2. Gemini via ModelGateway (cloud fallback)
    3. Hardcoded Vietnamese strings (last resort)

    The hint is a supplement — the main tutor_response remains in English.
    """
    logger.info("[vietnamese_node] Generating native-language hint...")
    start_time = time.time()

    errors = state.get("diagnosis_errors", [])
    learner_profile = state.get("learner_profile", {})
    level = learner_profile.get("level", "B1")
    native_language = learner_profile.get("native_language", "Vietnamese")

    try:
        gateway = await get_gateway()

        # Build prompt in the learner's native language
        if errors:
            error = errors[0]
            hint_prompt = (
                f"Briefly explain this English grammar error to a {level}-level learner "
                f"in {native_language} (2-3 sentences max):\n\n"
                f"Error: \"{error.get('span', '')}\" → \"{error.get('correction', '')}\"\n"
                f"Type: {error.get('type', 'unknown')}\n"
                f"English explanation: {error.get('explanation', '')}\n\n"
                f"Include a simple example. Do NOT switch to English."
            )
        else:
            hint_prompt = (
                f"In {native_language}, briefly praise the learner for writing correct English. "
                f"1-2 sentences only."
            )

        system_prompt = (
            f"You are a friendly English tutor. "
            f"Respond ONLY in {native_language}. Keep it short and encouraging."
        )

        # --- Attempt 1: local Qwen when it is registered, otherwise Groq ---
        native_hint: Optional[str] = None
        models_used: list[str] = []

        if _has_local_chat(gateway):
            qwen_result = await gateway.execute_task(
                "chat",
                {
                    "message": hint_prompt,
                    "system": system_prompt,
                    "max_tokens": 200,
                },
            )
            if qwen_result.get("success") and qwen_result.get("data"):
                raw = qwen_result["data"]
                native_hint = raw if isinstance(raw, str) else raw.get("text") or raw.get("response", "")
                models_used.append("qwen_native")
        if not native_hint:
            native_hint = await groq_chat(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": hint_prompt},
                ],
                max_tokens=200,
                timeout=_NATIVE_HINT_TIMEOUT_SECONDS,
            )
            if native_hint:
                models_used.append("groq_native")

        # --- Attempt 2: Gemini fallback ---
        if not native_hint and "gemini" in gateway._models:
            try:
                gemini_result = await gateway.invoke(
                    "gemini",
                    "chat",
                    {
                        "messages": [{"role": "user", "content": hint_prompt}],
                        "system_prompt": system_prompt,
                        "max_tokens": 200,
                    },
                )
                if gemini_result.get("success") and gemini_result.get("data"):
                    raw = gemini_result["data"]
                    native_hint = raw if isinstance(raw, str) else raw.get("response", "")
                    models_used.append("gemini_native")
            except Exception as gemini_err:
                logger.warning(f"[vietnamese_node] Gemini fallback failed: {gemini_err}")

        # --- Attempt 3: Hardcoded strings ---
        if not native_hint:
            native_hint = _get_predefined_native_hint(errors, native_language)
            models_used.append("native_fallback")

        latency_ms = int((time.time() - start_time) * 1000)
        logger.info(f"[vietnamese_node] Hint via {models_used} in {latency_ms}ms")
        return {
            "native_hint": native_hint,
            "models_used": models_used,
        }

    except Exception as e:
        logger.error(f"[vietnamese_node] Error: {e}")
        return {
            "native_hint": _get_predefined_native_hint(errors, native_language),
            "models_used": ["native_fallback"],
        }


# Last-resort hardcoded explanations, keyed by language name (matches the
# `native_language` values produced by api.utils.languages.iso_to_language_name).
# Only the most common onboarding languages get a translated dict — anything
# else falls back to a short English line rather than translating every string.
_PREDEFINED_NATIVE_EXPLANATIONS: Dict[str, Dict[str, str]] = {
    "Vietnamese": {
        "_no_errors": "Câu của bạn rất tốt! Tiếp tục cố gắng nhé! ",
        "_default": "Hãy chú ý quy tắc ngữ pháp này nhé!",
        "subject_verb_agreement": "Trong tiếng Anh, động từ phải hòa hợp với chủ ngữ. Với 'I/you/we/they' dùng động từ nguyên mẫu, với 'he/she/it' thêm -s hoặc -es.",
        "third_person_s": "Với chủ ngữ ngôi thứ 3 số ít (he, she, it), động từ cần thêm -s hoặc -es. Ví dụ: He goes, She works.",
        "past_tense": "Khi nói về quá khứ (yesterday, last week...), cần dùng thì quá khứ đơn. Động từ bất quy tắc cần học thuộc!",
        "present_perfect": "Thì hiện tại hoàn thành dùng: have/has + past participle. Ví dụ: have gone, has eaten.",
        "article": "Dùng 'a' trước phụ âm, 'an' trước nguyên âm (a, e, i, o, u). Ví dụ: a book, an apple.",
    },
    "Japanese": {
        "_no_errors": "あなたの文章はとても良いです!頑張り続けてください!",
        "_default": "この文法のルールに気をつけてください!",
        "subject_verb_agreement": "英語では動詞は主語と一致させる必要があります。'I/you/we/they'には原形、'he/she/it'には-sか-esを付けます。",
        "third_person_s": "三人称単数の主語(he, she, it)には、動詞に-sか-esを付けます。例:He goes, She works.",
        "past_tense": "過去のことを話すとき(yesterday, last weekなど)は過去形を使います。不規則動詞は覚える必要があります!",
        "present_perfect": "現在完了形は have/has + 過去分詞 を使います。例:have gone, has eaten.",
        "article": "子音の前には'a'、母音(a, e, i, o, u)の前には'an'を使います。例:a book, an apple.",
    },
    "Korean": {
        "_no_errors": "문장이 정말 좋아요! 계속 노력하세요!",
        "_default": "이 문법 규칙에 주의하세요!",
        "subject_verb_agreement": "영어에서는 동사가 주어와 일치해야 합니다. 'I/you/we/they'는 원형을, 'he/she/it'는 -s나 -es를 붙입니다.",
        "third_person_s": "3인칭 단수 주어(he, she, it)는 동사에 -s나 -es를 붙입니다. 예: He goes, She works.",
        "past_tense": "과거(yesterday, last week 등)를 말할 때는 과거 시제를 사용합니다. 불규칙 동사는 외워야 해요!",
        "present_perfect": "현재완료는 have/has + 과거분사를 사용합니다. 예: have gone, has eaten.",
        "article": "자음 앞에는 'a', 모음(a, e, i, o, u) 앞에는 'an'을 사용합니다. 예: a book, an apple.",
    },
    "Chinese": {
        "_no_errors": "你的句子很好!继续努力!",
        "_default": "请注意这个语法规则!",
        "subject_verb_agreement": "在英语中,动词必须与主语一致。'I/you/we/they'用原形动词,'he/she/it'要加-s或-es。",
        "third_person_s": "第三人称单数主语(he, she, it)的动词要加-s或-es。例如:He goes, She works.",
        "past_tense": "说过去的事情(yesterday, last week等)要用过去时。不规则动词需要记住!",
        "present_perfect": "现在完成时用:have/has + 过去分词。例如:have gone, has eaten.",
        "article": "辅音前用'a',元音(a, e, i, o, u)前用'an'。例如:a book, an apple.",
    },
}

_FALLBACK_NATIVE_NO_ERRORS = "Nice work, your sentence is correct! Keep practicing!"
_FALLBACK_NATIVE_DEFAULT = "Pay attention to this grammar rule!"


def _get_predefined_native_hint(errors: list, native_language: str) -> str:
    """Last-resort fallback explanation in the learner's native language."""
    explanations = _PREDEFINED_NATIVE_EXPLANATIONS.get(native_language)
    if not explanations:
        return _FALLBACK_NATIVE_NO_ERRORS if not errors else _FALLBACK_NATIVE_DEFAULT

    if not errors:
        return explanations["_no_errors"]

    error_type = errors[0].get("type", "").lower()
    return explanations.get(error_type, explanations["_default"])


_ASK_CLARIFY_HINTS: Dict[str, str] = {
    "Vietnamese": "Mình cần thêm thông tin: bạn muốn sửa câu, giải thích ngữ pháp, hay tạo bài tập?",
    "Japanese": "もう少し情報が必要です。文の訂正、文法の説明、練習問題の作成のどれがいいですか?",
    "Korean": "조금 더 알려주세요: 문장 교정, 문법 설명, 연습 문제 중 무엇을 원하시나요?",
    "Chinese": "我需要更多信息:你想要句子修正、语法讲解,还是练习题?",
}
_ASK_CLARIFY_HINT_DEFAULT = (
    "I need a bit more info: would you like a sentence correction, "
    "a grammar explanation, or a practice exercise?"
)


def _get_ask_clarify_hint(native_language: str) -> str:
    """Clarification hint in the learner's configured language (falls back to English)."""
    return _ASK_CLARIFY_HINTS.get(native_language, _ASK_CLARIFY_HINT_DEFAULT)


# ============================================================
# NODE 7: TEXT-TO-SPEECH (AI-POWERED via ModelGateway)
# ============================================================

async def tts_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Convert tutor response to speech using TTS model.
    
    Uses ModelGateway to:
    - Load Piper TTS only when audio is requested
    - Generate natural speech
    - Auto-unload after idle timeout
    """
    logger.info("[tts_node] Generating speech...")
    start_time = time.time()
    
    tutor_response = state.get("tutor_response", "")
    if not tutor_response:
        return {"tts_audio_bytes": None, "tts_audio_url": None}
    
    try:
        gateway = await get_gateway()
        
        # Clean response for TTS (remove emojis, etc.)
        clean_text = re.sub(r'[^\w\s.,!?\'-]', '', tutor_response)
        clean_text = clean_text[:500]  # Limit length
        
        # Call Piper TTS via ModelGateway
        result = await gateway.execute_task(
            "tts",
            {
                "text": clean_text,
                "voice_id": "en_US-lessac-medium",
                "speed": 0.9,  # Slightly slower for learners
            }
        )
        
        if result.get("success") and result.get("data"):
            audio_data = result["data"]
            audio_bytes = audio_data.get("audio_bytes")
            
            latency_ms = int((time.time() - start_time) * 1000)
            logger.info(f"[tts_node] Audio generated in {latency_ms}ms")

            return {
                "tts_audio_bytes": audio_bytes,
                "tts_duration_ms": audio_data.get("duration", 0) * 1000,
                "models_used": ["piper_tts"],
            }
        else:
            return {"tts_audio_bytes": None, "tts_audio_url": None}
        
    except Exception as e:
        logger.warning(f"[tts_node] TTS failed: {e}")
        return {
            "tts_audio_bytes": None,
            "tts_audio_url": None,
        }


# ============================================================
# NODE 8: ASK CLARIFICATION (Low Confidence Path)
# ============================================================

async def ask_clarify_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    Generate clarification question when confidence is low.
    
    Uses AI for more natural clarification questions.
    """
    logger.info("[ask_clarify_node] Generating clarification question...")

    user_input = state.get("user_input", "")
    learner_profile = state.get("learner_profile", {})
    level = learner_profile.get("level", "B1")
    native_language = learner_profile.get("native_language", "Vietnamese")

    try:
        gateway = await get_gateway()

        clarify_prompt = f"""A {level} level English learner said: "{user_input}"

I'm not sure what they need. Generate a friendly clarification question asking if they want:
1. Grammar correction
2. Explanation of a rule  
3. Practice exercises

Keep it short and friendly (1-2 sentences)."""

        response: Optional[str] = None
        model_used = "qwen_clarify"
        if _has_local_chat(gateway):
            result = await gateway.execute_task(
                "chat",
                {
                    "message": clarify_prompt,
                    "max_tokens": 100,
                }
            )
            if result.get("success") and result.get("data"):
                response = result["data"]
                if isinstance(response, dict):
                    response = response.get("text", response.get("response", ""))
        if not response:
            response = await groq_chat(
                [{"role": "user", "content": clarify_prompt}],
                max_tokens=100,
                timeout=_NATIVE_HINT_TIMEOUT_SECONDS,
            )
            model_used = "groq_clarify"
        if not response:
            model_used = "rule_fallback"
            response = (
                "I'm not quite sure what you need. Would you like me to:\n"
                "1. Correct your sentence\n"
                "2. Explain the grammar rule\n"
                "3. Create a practice exercise\n"
                "Please let me know!"
            )
        
        native_hint = _get_ask_clarify_hint(native_language)

        return {
            "tutor_response": response,
            "native_hint": native_hint,
            "strategy": "ask",
            "next_action": "ask",
            "path": "fast",
            "models_used": [model_used],
        }
        
    except Exception as e:
        logger.error(f"[ask_clarify_node] Error: {e}")
        return {
            "tutor_response": "Could you please clarify what you'd like help with?",
            "native_hint": _get_ask_clarify_hint(native_language),
            "strategy": "ask",
            "next_action": "ask",
            "path": "fast",
            "models_used": ["rule_fallback"],
        }
