"""What a cache key is made of: intent, concepts and relations in the question, scope and versions."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections import Counter
from typing import Any, Mapping, Optional, Sequence

from api.core.config import settings
from api.services.trace_cag.dependencies import (
    GRAPH_SCHEMA_VERSION,
    POLICY_SCHEMA_VERSION,
    stable_version_token,
)
from api.services.trace_cag.state import (
    TraceCAGState,
)

# Aliased from dependencies.py so this hard-gate check and the certificate/
# reverse-invalidation system below always agree on the current version.
_GRAPH_SCHEMA_VERSION: int = GRAPH_SCHEMA_VERSION  # clean runtime KG; invalidates contaminated buckets


_POLICY_VERSION: int = POLICY_SCHEMA_VERSION        # safe chat fallback; invalidates context-leaking entries


def _extract_lightweight_graph_concepts(user_input: str) -> list[str]:
    """Approximate root concepts before diagnosis for L1 bucket lookup."""
    text = user_input.lower()
    concepts: set[str] = set()

    pattern_map = {
        r"\b(i|you|we|they)\s+(is|was)\b": "concept:grammar.subject_verb_agreement",
        r"\b(he|she|it)\s+(go|want|need|have|do)\b": "concept:grammar.third_person_s",
        r"\byesterday\b.*\b(go|come|eat|buy|need|want)\b": "concept:grammar.past_time_markers",
        r"\b(have|has)\s+went\b": "concept:grammar.present_perfect",
        r"\bmore\s+better\b|\bmore\s+worse\b": "concept:grammar.comparatives",
        r"\bexplain\b|\bwhy\b|\bwhat does\b": "intent:explain",
        r"\bpractice\b|\bexercise\b|\bquiz\b": "intent:practice",
    }
    for pattern, concept in pattern_map.items():
        if re.search(pattern, text, re.IGNORECASE):
            concepts.add(concept)

    lexical_tokens = re.findall(r"[a-z]{4,}", text)
    for token in lexical_tokens[:8]:
        concepts.add(f"token:{token}")

    return sorted(concepts)


_L1_ENTITY_STOPWORDS = {
    "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
    "many", "much", "the", "a", "an", "of", "in", "on", "for", "to", "from",
    "by", "with", "and", "or", "that", "this", "those", "these", "was", "were",
    "is", "are", "did", "does", "do", "had", "has", "have", "came", "come",
    "out", "first", "film", "movie", "person", "company", "corporation",
    "behind", "makes", "made", "make", "creator", "created", "founder",
    "founded", "director", "directed", "writer", "author", "mother", "father",
    "wife", "brother", "grandfather", "born", "birth", "year", "date", "times",
    "taller", "higher", "country", "city", "language", "award", "won",
}


def _extract_l1_entities(user_input: str) -> set[str]:
    """Extract cheap stable entity-ish tokens for SCAR-L1 candidate pooling."""
    text = (user_input or "").lower()
    tokens = re.findall(r"[a-z0-9][a-z0-9'-]{2,}", text)
    entities = {
        token.strip("-'")
        for token in tokens
        if token not in _L1_ENTITY_STOPWORDS and len(token.strip("-'")) >= 3
    }
    return {token for token in entities if token}


def _answer_target_hint(user_input: str) -> str:
    """Cheap answer-target class used as a hard SCAR-L1 compatibility signal."""
    text = (user_input or "").lower()
    if any(token in text for token in ["when", "what year", "which year", "date"]):
        return "time"
    if any(token in text for token in ["where", "country", "city", "place", "located"]):
        return "place"
    if any(token in text for token in ["how many", "how much", "times", "number"]):
        return "number"
    if any(token in text for token in ["who", "mother", "father", "wife", "brother", "grandfather", "founder", "director"]):
        return "person"
    if any(token in text for token in ["which", "what"]):
        return "entity"
    return "feedback"


def _relation_hints(user_input: str) -> set[str]:
    """Map lexical cues into coarse relation classes for SCAR-L1 safety checks."""
    text = (user_input or "").lower()
    relation_map = {
        "founder": ("founder", "founded", "co-founded", "created", "creator"),
        "maker": ("makes", "made by", "manufacturer", "behind"),
        "birth": ("born", "birth"),
        "director": ("director", "directed"),
        "author": ("writer", "author", "wrote"),
        "family": ("mother", "father", "wife", "brother", "grandfather"),
        "mother": ("mother",),
        "father": ("father",),
        "wife": ("wife",),
        "brother": ("brother",),
        "grandfather": ("grandfather",),
        "time_order": ("came out first", "came first", "first", "earlier", "before", "released", "debut"),
        "comparison": ("taller", "higher", "larger", "older", "younger"),
        "location": ("where", "country", "city", "located", "place"),
        "award": ("award", "won"),
        "predecessor": ("predecessor", "succeeded"),
    }
    hints: set[str] = set()
    for relation, cues in relation_map.items():
        if any(cue in text for cue in cues):
            hints.add(relation)
    return hints


def _canonical_relation_hints(user_input: str) -> set[str]:
    """Encode the complete relation set as one deterministic certificate value."""
    hints = _relation_hints(user_input)
    return {"|".join(sorted(hints))} if hints else set()


# Word-boundary matching, not substring: "restraint" contains "train" and
# "whole"/"somewhere"/"nowhere" contain "who"/"where", so plain `in` routed
# ordinary sentences to the wrong intent. That intent feeds the graph bucket in
# _build_graph_bucket, so a misread put the turn in the wrong cache bucket.
_INTENT_EXPLAIN = re.compile(r"\b(?:why|explain|what does|how does)\b")


_INTENT_PRACTICE = re.compile(r"\b(?:practice|exercise|quiz|train)\b")


_INTENT_ASK = re.compile(r"\b(?:who|where|when|which|what|how many)\b")


def _benchmark_cache_scope(state: TraceCAGState) -> str:
    """Benchmark mode, or "" in production.

    Two modes answer the SAME question from different evidence, so they must not
    share a cache entry. The harness clears the in-process cache between modes,
    which hid this — but nothing stops a Redis entry written by one mode from
    being read by the next, and the identical omission in the dependency-token
    key already poisoned a run (cache hit 46.9%→6.2%).
    """
    return str((state.get("benchmark_metadata") or {}).get("_benchmark_mode") or "").strip().lower()


def _session_recap(state: Mapping[str, Any]) -> str:
    return str((state.get("learner_profile") or {}).get("session_recap") or "")


def _context_digest(history: Optional[Sequence[Mapping[str, Any]]], recap: str = "") -> str:
    """The last two exchanges (either history shape), plus the previous-session recap on a first turn."""
    # A first turn's prompt carries the recap and the reply may pick it back up ("last time you
    # asked..."), so it must not be served in a session with another recap.
    turns: list[tuple[str, str]] = []
    for message in history or []:
        if not isinstance(message, Mapping):
            continue
        if message.get("role") and message.get("content"):
            turns.append((str(message["role"]), str(message["content"])))
        elif message.get("user"):
            turns.append(("user", str(message["user"])))
            if message.get("ai"):
                turns.append(("assistant", str(message["ai"])))
    recent = [(role, " ".join(text.split()).lower()) for role, text in turns[-4:]]
    if recap.strip():
        recent.append(("recap", " ".join(recap.split()).lower()))
    if not recent:
        return ""
    return hashlib.sha256(json.dumps(recent, ensure_ascii=False).encode()).hexdigest()[:16]


def _build_cache_key(
    user_scope: "str | None",
    user_input: str,
    level: str,
    benchmark_scope: str = "",
    context_digest: str = "",
) -> str:
    """The one place a response-cache key is built. It had been open-coded in
    both the read and the write path, so a change to one silently diverged."""
    normalized = user_input.strip().lower()
    raw = f"{user_scope}||{normalized}||{level}" if user_scope else f"{normalized}||{level}"
    if benchmark_scope:
        raw = f"{raw}||{benchmark_scope}"
    if context_digest:
        raw = f"{raw}||ctx:{context_digest}"
    return hashlib.md5(raw.encode()).hexdigest()


def _infer_intent_pre_diagnosis(user_input: str) -> str:
    text = (user_input or "").lower()
    if _INTENT_EXPLAIN.search(text):
        return "explain"
    if _INTENT_PRACTICE.search(text):
        return "practice"
    if text.rstrip().endswith("?") or _INTENT_ASK.search(text):
        return "ask"
    return "correct"


# Common phrases users write to request a native-language explanation.
# Covers English phrases and common native scripts for supported languages.
_NATIVE_REQUEST_PHRASES = (
    "explain in",
    "explain it in",
    "say it in",
    "tell me in",
    "in my language",
    # Vietnamese
    "giải thích bằng",
    "bằng tiếng việt",
    "dùng tiếng việt",
    "nói bằng tiếng",
    # Japanese
    "日本語で",
    "説明して",
    # Korean
    "한국어로",
    "설명해",
    # Chinese
    "用中文",
    "用中文解释",
    # Spanish
    "explícame en",
    "en español",
    # French
    "expliquer en",
    "en français",
)


def _detect_native_request(user_input: str) -> bool:
    """Return True when the user is explicitly asking for a native-language explanation."""
    lower = (user_input or "").lower()
    return any(phrase in lower for phrase in _NATIVE_REQUEST_PHRASES)


# What of a learner profile the reply prompt reads (generate._personalization_hint). Learner facts and
# memory switch the cache off for the turn; the session recap is first-turn context (_context_digest).
_PROMPT_PROFILE_FIELDS = ("level", "native_language", "goal", "interest", "profile_brief")


def prompt_profile_version(profile: Mapping[str, Any]) -> str:
    """Moves exactly when the reply prompt would change."""
    # Not the learner epoch: it moves on every applied observation, i.e. every chat turn, and
    # versioning on it erased each answer before it could be reused.
    errors = profile.get("common_errors")
    top_error = Counter(str(e) for e in errors).most_common(1)[0][0] if isinstance(errors, list) and errors else ""
    projection = {field: str(profile.get(field) or "") for field in _PROMPT_PROFILE_FIELDS}
    return stable_version_token({**projection, "top_error": top_error}, prefix="profile")


def _profile_epoch(profile: Mapping[str, Any]) -> int:
    level = str(profile.get("level") or "B1").upper()
    version = str(profile.get("_profile_version") or "")
    if version:
        return int(hashlib.md5(f"{level}|{version}".encode()).hexdigest()[:8], 16)
    sessions_completed = int(profile.get("sessions_completed") or 0)
    vocabulary_count = int(profile.get("vocabulary_count") or 0)
    common_errors = profile.get("common_errors") or []
    error_bucket = len(common_errors) // 2 if isinstance(common_errors, list) else 0
    learner_state_epoch = int(profile.get("_learner_state_epoch") or 0)
    key = (
        f"{level}|{sessions_completed // 3}|{vocabulary_count // 200}|"
        f"{error_bucket}|{learner_state_epoch}"
    )
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16)


def _user_cache_scope(state: Mapping[str, Any]) -> str | None:
    """Non-reversible scope for personalized response caches only."""
    if not state.get("user_id"):
        return ""
    secret = settings.SECRET_KEY or settings.LEARNER_STATE_INTERNAL_TOKEN
    if not secret:
        return None
    return hmac.new(
        secret.encode(), str(state["user_id"]).encode(), hashlib.sha256
    ).hexdigest()[:24]


def _build_graph_bucket(
    user_input: str,
    level: str,
    intent: str,
    profile_epoch: int,
    conversation_history: list[dict[str, Any]],
    *,
    user_scope: str,
) -> str:
    """Cheap graph-aware bucket used for L1 candidate lookup."""
    concepts = _extract_lightweight_graph_concepts(user_input)
    if not concepts:
        concepts = ["token:generic"]
    bucket_material = "|".join([
        user_scope,
        level,
        intent,
        str(profile_epoch),
        str(len(conversation_history) // 2),
    ] + concepts[:5])
    return hashlib.md5(bucket_material.encode()).hexdigest()


def _build_l1_bucket_aliases(
    user_input: str,
    level: str,
    intent: str,
    profile_epoch: int,
    conversation_history: list[dict[str, Any]],
    *,
    user_scope: str,
) -> list[str]:
    """Return primary and SCAR-L1 alias buckets for near-hit candidate pooling."""
    primary = _build_graph_bucket(
        user_input, level, intent, profile_epoch, conversation_history, user_scope=user_scope,
    )
    aliases = [primary]
    conv_bucket = str(len(conversation_history) // 2)
    entities = sorted(_extract_l1_entities(user_input))[:8]
    relations = sorted(_relation_hints(user_input))[:5]
    answer_target = _answer_target_hint(user_input)

    if entities or relations:
        material = "|".join([
            user_scope,
            "scar_l1_state",
            str(level),
            str(intent),
            str(profile_epoch),
            conv_bucket,
            answer_target,
        ] + relations + entities)
        aliases.append(hashlib.md5(material.encode()).hexdigest())

    if entities:
        material = "|".join([
            user_scope,
            "scar_l1_entity",
            str(level),
            str(intent),
            str(profile_epoch),
            conv_bucket,
        ] + entities)
        aliases.append(hashlib.md5(material.encode()).hexdigest())

    # Per-entity aliases: hashing the full entity set makes the pool brittle —
    # one extra surface token in a paraphrase changes the hash entirely. A
    # coarse per-entity pool lets near-hits collide; safety is enforced
    # downstream by the PCC hard gates and risk scoring in decide_l1_reuse.
    for entity in entities[:5]:
        material = "|".join([
            user_scope,
            "scar_l1_entity1",
            str(level),
            str(profile_epoch),
            entity,
        ])
        aliases.append(hashlib.md5(material.encode()).hexdigest())

    return list(dict.fromkeys(alias for alias in aliases if alias))
