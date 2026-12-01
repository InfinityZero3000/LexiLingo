"""Shared per-concept cards: the learner's mastery band picks the card, the card holds no learner data."""

from __future__ import annotations

import asyncio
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
BAND_NEW_BELOW = 0.40
BAND_DEVELOPING_BELOW = 0.70
MAX_SERVED_EVIDENCE = 2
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

    def as_state(self, served: bool = False) -> dict[str, Any]:
        return {
            "key": self.key,
            "band": self.band,
            "hit": self.hit,
            "would_hit_any_status": self.would_hit_any_status,
            "reason": self.reason,
            "concept_id": self.concept_id,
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


def pick_concept(state: Mapping[str, Any]) -> str:
    for source in ("diagnosis_root_causes", "kg_seed_concepts"):
        for cid in state.get(source) or []:
            if isinstance(cid, str) and cid:
                return cid
    return ""


def _kg_version() -> str:
    from api.services.kg_service_v3 import get_kg_service

    return get_kg_service().get_kg_content_version()


def _cache_get(key: str) -> tuple[bool, dict[str, Any] | None]:
    entry = _cache.get(key)
    if entry is None or time.monotonic() - entry[0] > CACHE_TTL_S:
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


async def lookup_for_state(state: Mapping[str, Any]) -> CardLookup | None:
    """None when the turn is not eligible (no concept) or the lookup could not even start."""
    try:
        concept_id = pick_concept(state)
        if not concept_id:
            return None
        profile = state.get("learner_profile") or {}
        rows = state.get("learner_concept_states") or {}
        return await lookup_card(
            concept_id,
            str(profile.get("level") or "B1"),
            profile.get("native_language"),
            rows.get(concept_id),
            _kg_version(),
        )
    except Exception as exc:
        logger.debug("[concept_cards] state lookup failed: %s", exc)
        return None


def render_card_context(card: Mapping[str, Any], top_evidence: list[Mapping[str, Any]] | None = None) -> str:
    parts = [f"[CONCEPT_CARD:{card.get('concept_id', '')}:{card.get('band', '')}]", str(card.get("body") or "").strip()]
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
