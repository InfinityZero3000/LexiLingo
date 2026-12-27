"""
Lexi chat pipeline service — owns the actual conversation turn orchestration
(session bootstrapping, STT, TraceCAG, TTS, persistence) so the route module
only has to parse requests and shape responses.

Extracted from api/routes/lexi_chat.py so /chat and /stream share one
implementation without the orchestration living in a route handler.
"""

import asyncio
import json
import logging
import os
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncGenerator, Coroutine, Dict, List, NamedTuple, Optional, Tuple

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from api.core.quota_guard import LLM_FREE_TIER_KEY, refund_daily_request
from api.core.auth import AuthenticatedUser, assert_session_owner
from api.models.schemas import MAX_CHAT_MESSAGE_CHARS
from api.utils.cursor import to_iso_timestamp
from api.services.lexi_memory import load_memory_block, save_facts
from api.services.lexi_reply_stream import ReplyStreamer, chunk_texts
from api.services.lexi_session_store import LexiSessionStore, get_lexi_store
from api.services.lexi_idempotency_store import IdempotencyClaim, LexiIdempotencyStore, get_lexi_idempotency_store
from api.services.lexi_pipeline_helpers import (
    sanitize_lexi_response as _sanitize_lexi_response,
    synthesize_tts as _synthesize_tts,
    transcribe_audio as _transcribe_audio,
)

logger = logging.getLogger(__name__)

lexi_store: LexiSessionStore = get_lexi_store()
lexi_idempotency_store: LexiIdempotencyStore = get_lexi_idempotency_store()

SAFE_FIXED_RESPONSE = (
    "Squawk! I'm temporarily unavailable right now. "
    "Please try again in a moment."
)
SAFE_RESPONSE_MODEL = "trace-cag_safe_response"
# The turn an apology refunds is the one enforce_llm_quota charged.
FREE_CHAT_QUOTA_KEY = LLM_FREE_TIER_KEY
BUSY_RETRY_AFTER_SECONDS = 15

STREAM_PERSIST_TIMEOUT_S = 5.0
# /chat has nothing on the wire yet, so a slow save is worth waiting for longer.
CHAT_PERSIST_TIMEOUT_S = 15.0
# Turn ids a session remembers as counted, so a retried save cannot count one twice.
COUNTED_TURNS_KEPT = 50

# The event loop holds tasks weakly; a save must outlive a request that was cancelled.
_detached: set["asyncio.Future[Any]"] = set()


def _chunk_event(text: str) -> str:
    return f"event: chunk\ndata: {json.dumps({'text': text})}\n\n"


async def settle_unanswered_turn(user_id: str, model_used: str, charged_at: float) -> Dict[str, Any]:
    """An apology is not an answer: give the free turn back and tell the app when to try again."""
    if model_used != SAFE_RESPONSE_MODEL:
        return {}
    await refund_daily_request(user_id, FREE_CHAT_QUOTA_KEY, charged_at)
    return {"retry_after": BUSY_RETRY_AFTER_SECONDS}


def audit_status(model_used: str) -> str:
    """The canned apology is a 200 for the client but a failed turn for ops;
    reporting it as "success" hid a dead provider from the audit trail."""
    return "degraded" if model_used == SAFE_RESPONSE_MODEL else "success"


def mongo_message_doc(message: Dict[str, Any], session_id: str, user_id: str) -> Dict[str, Any]:
    """A message as stored in Mongo. `stored_at` stays out of the Redis copy (not JSON)."""
    return {**message, "session_id": session_id, "user_id": user_id, "stored_at": datetime.now(timezone.utc)}


def session_turn_update(user_id: str, timestamp_iso: str, added: int) -> Dict[str, Any]:
    """The one update every writer of a Lexi turn applies to `lexi_sessions`.

    `user_id` is only ever set on insert: the old `$set` let a turn rewrite the
    owner of an existing session.
    """
    return {
        "$set": {"updated_at": timestamp_iso, "last_activity_at": datetime.now(timezone.utc)},
        "$inc": {"message_count": added},
        "$setOnInsert": {
            "user_id": user_id,
            "created_at": timestamp_iso,
            "title": "Lexi Chat",
            "persona": "lexi",
        },
    }


# SSE stream settings
HEARTBEAT_INTERVAL_S = 2.5  # how often to send a heartbeat to keep proxies alive
CONTEXT_DEADLINE_S = 15.0  # orch(45) + ctx(15) + LLM must fit in 90s


def env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


def _turn_skill(input_type: str | None) -> str:
    """A spoken turn is speaking practice; a typed one is writing practice."""
    return "speaking" if (input_type or "").strip().lower() == "voice" else "writing"


def _turn_usage(
    diagnosis: Dict[str, int],
    generation: Dict[str, Any],
    *,
    diagnosis_billed: bool,
    generation_attempted: bool,
) -> Dict[str, Any]:
    """Provider tokens of this turn's LLM calls, and whether every billed call reported them."""
    # provider: all billed calls reported. partial: one did not, the sum is a floor. none: no LLM call.
    generated = generation if generation.get("source") == "provider" else {}
    keys = ("prompt_tokens", "completion_tokens", "cached_tokens")
    total: Dict[str, Any] = {k: int(diagnosis.get(k) or 0) + int(generated.get(k) or 0) for k in keys}
    expected = [(diagnosis_billed, bool(diagnosis)), (generation_attempted, bool(generated))]
    if not any(billed for billed, _ in expected):
        total["source"] = "none"
    else:
        total["source"] = "provider" if all(seen for billed, seen in expected if billed) else "partial"
    return total


# ─── Request / Response Models ───────────────────────────────────────────────
class LexiChatRequest(BaseModel):
    """Request to chat with Lexi."""
    user_id: str = Field(default="demo_user", description="User identifier")
    session_id: Optional[str] = Field(default=None, description="Existing session ID")
    message: str = Field(..., min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS, description="User message text")
    input_type: str = Field(default="text", description="'text' or 'voice'")
    audio_base64: Optional[str] = Field(default=None, description="Base64 audio for STT")
    enable_tts: bool = Field(default=True, description="Generate TTS audio response")
    learner_level: str = Field(default="B1", description="CEFR level: A1-C2")
    native_language: str = Field(default="vi", description="ISO 639-1 code, e.g. vi/en/ja")
    story_context: Optional[str] = Field(default=None, max_length=4000, description="Story/adventure context")


class LexiCorrection(BaseModel):
    """A grammar/vocabulary correction."""
    error_span: str = ""
    correction: str = ""
    error_type: str = ""
    explanation: str = ""


class LexiSuggestedPractice(BaseModel):
    """A one-tap follow-up practice prompt tied to the concept behind the
    mistake just made (not a generic weak-spot scan)."""
    concept_id: str
    concept_title: str
    prompt: str


class LexiCourseSuggestion(BaseModel):
    """A real course row from the catalog, attached so the client renders a
    tappable card instead of a course name the model typed out."""
    course_id: str
    title: str
    level: Optional[str] = None
    description: Optional[str] = None
    thumbnail_url: Optional[str] = None
    total_lessons: int = 0
    estimated_duration: int = 0


class LexiChatResponse(BaseModel):
    """Structured response from Lexi."""
    success: bool = True
    session_id: str
    message_id: str
    lexi_response: str
    audio_base64: Optional[str] = None
    corrections: List[LexiCorrection] = []
    linked_concepts: List[str] = []
    concept_labels: Dict[str, str] = {}
    suggested_practice: Optional[LexiSuggestedPractice] = None
    suggested_courses: List[LexiCourseSuggestion] = []
    native_hint: Optional[str] = None
    scores: Optional[Dict[str, Any]] = None
    story_context: Optional[str] = None
    metadata: Dict[str, Any] = {}


class LexiSessionResponse(BaseModel):
    """Response for session creation."""
    success: bool = True
    session_id: str
    created_at: str
    persona: str = "lexi"


class LexiSessionRequest(BaseModel):
    """Request to create a Lexi session."""
    user_id: str = Field(default="demo_user", description="User identifier")


class LexiSessionRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class LexiSessionSummary(BaseModel):
    session_id: str
    user_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class LexiSessionListResponse(BaseModel):
    success: bool = True
    sessions: List[LexiSessionSummary] = []


async def _build_session_recap(
    db: AsyncIOMotorDatabase,
    user_id: str,
    current_session_id: str,
) -> Optional[str]:
    """A short reminder of what the learner was talking about last time,
    fed into the system prompt so Lexi can open a fresh session like it
    remembers them — mirrors what a human tutor would naturally do.

    Only meaningful on a genuinely fresh conversation (empty history), so
    callers should skip this for any session that already has turns.
    """
    try:
        last_session = await db["lexi_sessions"].find_one(
            {
                "user_id": user_id,
                "session_id": {"$ne": current_session_id},
                "message_count": {"$gt": 0},
            },
            sort=[("updated_at", -1)],
        )
        if not last_session:
            return None

        last_user_message = await db["lexi_messages"].find_one(
            {"session_id": last_session["session_id"], "role": "user"},
            sort=[("timestamp", -1)],
        )
        if not last_user_message:
            return None

        content = str(last_user_message.get("content") or "").strip()
        if not content:
            return None
        return content[:150]
    except Exception as exc:
        # warning, not debug: this is a purely optional enhancement, but a
        # silent debug-level swallow here would hide a real bug (wrong
        # field name, schema drift) with zero production visibility.
        logger.warning("[lexi_chat] session recap lookup failed: %s", exc)
        return None


def concept_labels(concept_ids: List[str]) -> Dict[str, str]:
    """Concept id -> KG title; many ids (hashed slugs) cannot be turned into a label client-side."""
    if not concept_ids:
        return {}
    try:
        from api.services.kg_service_v3 import get_kg_service

        known = get_kg_service().get_concepts()
    except Exception:
        return {}
    labels: Dict[str, str] = {}
    for cid in concept_ids:
        title = (known.get(cid) or {}).get("title")
        if isinstance(title, str) and title.strip():
            labels[cid] = title.strip()
    return labels


def _build_suggested_practice(
    weak_concepts: List[str],
    has_correction: bool,
) -> Optional[LexiSuggestedPractice]:
    """One-tap practice follow-up tied to the concept behind *this turn's*
    mistake — not a generic "you're weak at X" scan (a generic scan has no
    idea what the learner just got wrong). Only offered when there actually
    was a correction this turn, so a clean sentence doesn't get nagged.
    """
    if not has_correction or not weak_concepts:
        return None
    try:
        from api.services.kg_service_v3 import get_kg_service

        concept_id = str(weak_concepts[0])
        meta = get_kg_service().get_concepts().get(concept_id, {})
        title = str(meta.get("title") or concept_id)
        return LexiSuggestedPractice(
            concept_id=concept_id,
            concept_title=title,
            prompt=f'Quiz me with one short question on "{title}". Don\'t give the answer until I reply.',
        )
    except Exception as exc:
        # warning, not debug: same reasoning as _build_session_recap above —
        # this must stay visible in production logs, not silently vanish.
        logger.warning("[lexi_chat] suggested_practice lookup failed: %s", exc)
        return None


_CARD_UNAVAILABLE_FACTS = (
    "The learner asked about their own profile or the app's courses, but their "
    "data could not be loaded right now. Say that in one short sentence and "
    "suggest the Courses tab or trying again in a moment. Never claim the app "
    "has no courses.\n"
)

# A turn that did not ask about the learner never waits longer than this for
# the card; the fetch carries on and fills the cache for the next turn.
_PROFILE_WAIT_SECONDS = 0.6


class _CardContext(NamedTuple):
    facts: str = ""
    courses: Tuple[Any, ...] = ()
    # Merged into learner_profile: level, goal, interest, profile_brief.
    profile: Dict[str, str] = {}
    # False when the card did not arrive in time: this turn's prompt lacks part of the profile.
    resolved: bool = False


async def _resolve_learner_card(user_id: str, user_text: str) -> _CardContext:
    """What the database says about this learner, for this turn.

    Two layers from one cached card:
      - every turn: a short profile (level, goal, interest, first name, what
        they are studying, weakest skill) so ordinary replies are personal;
      - only when the message asks about the learner or courses: the full fact
        block and real course rows.

    Never raises. Both callers run this as a task alongside orchestrator
    warmup, so an exception here would either derail an otherwise fine turn
    into the degraded retry path or be left unretrieved on a timeout — losing
    the learner's name is not worth either.
    """
    from api.services.learner_card import (
        course_suggestions,
        detect_learner_intents,
        get_learner_card,
        profile_defaults,
        render_card_facts,
        render_profile_brief,
    )
    from api.utils.languages import iso_to_language_name

    try:
        intents = detect_learner_intents(user_text)
        # A recall question is answered from memory and history, which the card does not hold.
        data_intents = intents - {"recall"}
        # Course availability and enrollment can change between chat turns.
        fetch = asyncio.ensure_future(
            get_learner_card(user_id, refresh=True) if "course" in intents else get_learner_card(user_id)
        )
        try:
            card = await asyncio.wait_for(
                asyncio.shield(fetch), timeout=None if data_intents else _PROFILE_WAIT_SECONDS
            )
        except asyncio.TimeoutError:
            card = None
        # INFO, not debug: this is how you tell from production logs whether
        # the feature is reaching learners at all, or silently degrading
        # because the internal channel is misconfigured.
        logger.info(
            "[lexi_chat] learner card intents=%s resolved=%s",
            sorted(intents),
            bool(card),
        )
        if not card:
            # Silence here made the tutor improvise "I don't have a list of
            # courses" as if the app had none.
            return _CardContext(
                facts=_CARD_UNAVAILABLE_FACTS if data_intents else render_card_facts({}, intents)
            )

        profile = dict(profile_defaults(card))
        brief = render_profile_brief(
            card, iso_to_language_name(str(card.get("native_language") or ""))
        )
        if brief:
            profile["profile_brief"] = brief
        return _CardContext(
            facts=render_card_facts(card, intents) if intents else "",
            courses=tuple(
                LexiCourseSuggestion(**item)
                for item in course_suggestions(card, intents)
            ),
            profile=profile,
            resolved=True,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("[lexi_chat] learner card unavailable (non-fatal): %s", exc)
        return _CardContext()


class _LeaseLost(Exception):
    """The idempotency lease was gone when the turn was about to be saved."""


def idempotency_request_hash(request: "LexiChatRequest") -> str:
    import hashlib

    payload = {
        "user_id": request.user_id,
        "session_id": request.session_id,
        "message": request.message,
        "input_type": request.input_type,
        "audio_base64": request.audio_base64,
        "enable_tts": request.enable_tts,
        "learner_level": request.learner_level,
        "native_language": request.native_language,
        "story_context": request.story_context,
    }
    normalized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


async def remember_response(
    *, claim: IdempotencyClaim, response: Dict[str, Any], model_used: str
) -> None:
    # A canned apology must leave the key free for a real retry.
    if model_used != SAFE_RESPONSE_MODEL:
        if not await lexi_idempotency_store.finish(claim, response):
            logger.warning("Lexi response skipped after lease expiry")


# ─── Session bootstrapping ───────────────────────────────────────────────────
async def ensure_session_owner(
    session_id: str,
    current_user: AuthenticatedUser,
    db: AsyncIOMotorDatabase,
) -> Dict[str, Any]:
    session_doc = await db["lexi_sessions"].find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    assert_session_owner(session_doc, current_user)
    return session_doc


def assert_cached_session_owner(
    cached_session: Dict[str, Any] | None,
    current_user: AuthenticatedUser,
) -> None:
    if cached_session:
        assert_session_owner(cached_session, current_user)


async def get_cached_session_with_messages(
    session_id: str,
) -> tuple[Dict[str, Any] | None, List[Dict[str, Any]]]:
    if callable(getattr(type(lexi_store), "get_session_with_messages", None)):
        return await lexi_store.get_session_with_messages(session_id)

    cached_session, cached_messages = await asyncio.gather(
        lexi_store.get_session(session_id),
        lexi_store.get_messages(session_id),
    )
    return cached_session, cached_messages


def session_cache_payload(
    session_doc: Dict[str, Any],
    default_count: int = 0,
) -> Dict[str, Any]:
    """The one shape a Mongo session doc takes when it is put back in Redis."""
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "session_id": session_doc.get("session_id"),
        "user_id": session_doc.get("user_id", "demo_user"),
        "created_at": session_doc.get("created_at", now_iso),
        "updated_at": session_doc.get("updated_at", now_iso),
        "title": session_doc.get("title", "Lexi Chat"),
        "message_count": session_doc.get("message_count", default_count),
        "persona": session_doc.get("persona", "lexi"),
        "story_context": session_doc.get("story_context"),
    }


async def prepare_existing_lexi_session(
    session_id: str,
    current_user: AuthenticatedUser,
    db: AsyncIOMotorDatabase,
) -> List[Dict[str, Any]]:
    cached_session, cached_messages = await get_cached_session_with_messages(session_id)
    cached_owner = str((cached_session or {}).get("user_id") or "")
    # Redis is allkeys-lru, so the message list can be evicted while the session
    # key survives. Trusting that cache would hand the model an empty history.
    cache_lost_history = (
        bool(cached_session)
        and not cached_messages
        and int((cached_session or {}).get("message_count") or 0) > 0
    )
    if cached_session and cached_owner and not cache_lost_history:
        assert_cached_session_owner(cached_session, current_user)
        return cached_messages

    try:
        session_doc = await ensure_session_owner(session_id, current_user, db)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        assert_cached_session_owner(cached_session, current_user)
        if not cached_session:
            raise
        return cached_messages

    assert_cached_session_owner(cached_session, current_user)
    if cached_session and not cache_lost_history:
        return cached_messages

    docs = await (
        db["lexi_messages"]
        .find({"session_id": session_id})
        .sort("timestamp", -1)
        .limit(10)
        .to_list(length=10)
    )
    docs.reverse()
    history = [
        {
            "id": doc.get("id") or doc.get("message_id") or str(doc.get("_id", "")),
            "role": doc.get("role", "user"),
            "content": doc.get("content", ""),
            "timestamp": to_iso_timestamp(doc.get("timestamp")),
        }
        for doc in docs
    ]
    # Without this the cache restarts from this turn alone (and message_count
    # from 0), so the next turn's context shrinks from 10 messages to 2.
    try:
        payload = session_cache_payload(session_doc)
        payload["story_context"] = payload["story_context"] or (cached_session or {}).get("story_context")
        await lexi_store.set_session(session_id, payload)
        await lexi_store.delete_messages(session_id)
        await append_lexi_messages(session_id, history)
    except Exception as exc:
        logger.warning("[lexi_chat] session cache rehydrate failed: %s", exc)
    return history


async def persist_duplex_voice_turn(
    db: AsyncIOMotorDatabase,
    *,
    session_id: str,
    user_id: str,
    turn_id: str,
    user_text: str,
    assistant_text: str,
) -> None:
    """Idempotently persist one completed duplex turn."""
    timestamp, reply_timestamp = turn_timestamps()
    messages = [
        {"id": f"voice-user-{turn_id}", "role": "user", "content": user_text, "timestamp": timestamp},
        {"id": f"voice-assistant-{turn_id}", "role": "assistant", "content": assistant_text,
         "timestamp": reply_timestamp},
    ]
    # One at a time: the question must get the smaller `_id` too.
    results = [
        await db["lexi_messages"].update_one(
            {"id": message["id"], "session_id": session_id},
            {"$setOnInsert": mongo_message_doc(message, session_id, user_id)},
            upsert=True,
        )
        for message in messages
    ]
    inserted = [
        message for message, result in zip(messages, results) if result.upserted_id
    ]
    if not inserted:
        return
    await asyncio.gather(
        append_lexi_messages(session_id, inserted),
        db["lexi_sessions"].update_one(
            {"session_id": session_id, "user_id": user_id},
            session_turn_update(user_id, timestamp, len(inserted)),
        ),
    )


async def create_lexi_session_for_user(
    session_id: str,
    user_id: str,
    story_context: Optional[str],
    db: AsyncIOMotorDatabase,
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    await asyncio.gather(
        lexi_store.set_session(session_id, {
            "session_id": session_id,
            "user_id": user_id,
            "created_at": now_iso,
            "updated_at": now_iso,
            "title": "Lexi Chat",
            "message_count": 0,
            "persona": "lexi",
            "story_context": story_context,
        }),
        lexi_store.init_messages(session_id),
        db["lexi_sessions"].update_one(
            {"session_id": session_id},
            {
                "$set": {
                    "session_id": session_id,
                    "user_id": user_id,
                    "title": "Lexi Chat",
                    "created_at": now_iso,
                    "updated_at": now_iso,
                    "message_count": 0,
                    "persona": "lexi",
                    "story_context": story_context,
                    "last_activity_at": datetime.now(timezone.utc),
                }
            },
            upsert=True,
        ),
    )


async def append_lexi_messages(
    session_id: str,
    messages: List[Dict[str, Any]],
) -> None:
    if callable(getattr(type(lexi_store), "append_messages", None)):
        await lexi_store.append_messages(session_id, messages)
        return

    await asyncio.gather(
        *(lexi_store.append_message(session_id, message) for message in messages)
    )


# ─── Turn persistence ────────────────────────────────────────────────────────
def _forget_detached(task: "asyncio.Future[Any]") -> None:
    _detached.discard(task)
    if not task.cancelled():
        task.exception()


def _detach(coro: Coroutine[Any, Any, Any]) -> "asyncio.Task[Any]":
    """Run to completion even if the awaiting request is cancelled (await it through `shield`)."""
    task = asyncio.create_task(coro)
    _detached.add(task)
    task.add_done_callback(_forget_detached)
    return task


class SavedTurn(NamedTuple):
    # The stored assistant text: an earlier attempt's when this one is a retry.
    reply: str
    story_context: Optional[str]
    is_new: bool


async def release_claim(claim: IdempotencyClaim, saves: List["asyncio.Task[SavedTurn]"]) -> None:
    """Free the key, but not while a save of its turn is still running."""
    def _release(*_: Any) -> "asyncio.Task[Any]":
        return _detach(lexi_idempotency_store.finish(claim))

    if saves and not saves[0].done():
        saves[0].add_done_callback(_release)
    else:
        await asyncio.shield(_release())


def turn_timestamps() -> Tuple[str, str]:
    """Question then answer: readers sort by timestamp, so the two must never tie."""
    asked = datetime.now(timezone.utc)
    # Fixed width, so the strings sort like the instants they name.
    return (
        asked.isoformat(timespec="microseconds"),
        (asked + timedelta(milliseconds=1)).isoformat(timespec="microseconds"),
    )


def turn_messages(
    claim: Optional[IdempotencyClaim], user_text: str, reply: str
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The two messages of a turn; under a claim their ids are the same on every retry."""
    asked_at, answered_at = turn_timestamps()

    def _message(role: str, content: str, timestamp: str) -> Dict[str, Any]:
        # claim.key already holds user, session and idempotency key.
        message_id = (
            uuid.uuid5(uuid.NAMESPACE_URL, f"{claim.key}\n{claim.request_hash}\n{role}")
            if claim is not None
            else uuid.uuid4()
        )
        return {"id": str(message_id), "role": role, "content": content, "timestamp": timestamp}

    return _message("user", user_text, asked_at), _message("assistant", reply, answered_at)


async def _upsert_message(
    db: AsyncIOMotorDatabase, message: Dict[str, Any], session_id: str, user_id: str, **extra: Any
) -> bool:
    """True when this call inserted the message."""
    try:
        result = await db["lexi_messages"].update_one(
            {"id": message["id"], "session_id": session_id},
            {"$setOnInsert": {**mongo_message_doc(message, session_id, user_id), **extra}},
            upsert=True,
        )
    except DuplicateKeyError:
        return False
    return result.upserted_id is not None


async def _store_turn_once(
    db: AsyncIOMotorDatabase,
    *,
    session_id: str,
    user_id: str,
    user_message: Dict[str, Any],
    assistant_message: Dict[str, Any],
    unanswered: bool,
    create_session: bool,
) -> Tuple[str, bool, bool]:
    """Idempotent Mongo write; returns (stored reply, inserted now, apology replaced).

    The first stored reply wins, except that a real answer replaces an apology.
    """
    await _upsert_message(db, user_message, session_id, user_id)
    inserted = await _upsert_message(
        db, assistant_message, session_id, user_id, **({"unanswered": True} if unanswered else {})
    )
    reply = assistant_message["content"]
    replaced = False
    if not inserted:
        key = {"id": assistant_message["id"], "session_id": session_id}
        if not unanswered:
            result = await db["lexi_messages"].update_one(
                {**key, "unanswered": True},
                {"$set": {"content": reply}, "$unset": {"unanswered": ""}},
            )
            replaced = result.modified_count > 0
        if not replaced:
            stored = await db["lexi_messages"].find_one(key)
            reply = str((stored or {}).get("content") or reply)

    update = session_turn_update(user_id, user_message["timestamp"], 2)
    if create_session:
        await db["lexi_sessions"].update_one(
            {"session_id": session_id}, {"$setOnInsert": update["$setOnInsert"]}, upsert=True
        )
    await db["lexi_sessions"].update_one(
        {"session_id": session_id, "counted_turns": {"$ne": user_message["id"]}},
        {
            **update,
            "$push": {"counted_turns": {"$each": [user_message["id"]], "$slice": -COUNTED_TURNS_KEPT}},
        },
    )
    return reply, inserted, replaced


async def _cache_turn_once(session_id: str, messages: List[Dict[str, Any]], replaced: bool) -> None:
    history = list(await lexi_store.get_messages(session_id))
    cached_ids = {message.get("id") for message in history}
    assistant = messages[-1]
    if replaced and assistant["id"] in cached_ids:
        history = [
            {**m, "content": assistant["content"]} if m.get("id") == assistant["id"] else m
            for m in history
        ]
        await lexi_store.delete_messages(session_id)
        await append_lexi_messages(session_id, history)
        return
    missing = [message for message in messages if message["id"] not in cached_ids]
    if missing:
        await append_lexi_messages(session_id, missing)


async def persist_lexi_turn(
    db: AsyncIOMotorDatabase,
    *,
    session_id: str,
    user_id: str,
    user_message: Dict[str, Any],
    assistant_message: Dict[str, Any],
    facts: Dict[str, str],
    since: datetime,
    story_context: Optional[str],
    retryable: bool,
    unanswered: bool = False,
) -> SavedTurn:
    """Store one finished chat turn; a `retryable` (claimed) turn can be saved again safely."""
    mongo_count: Optional[int] = None
    reply = assistant_message["content"]
    is_new = True
    had_session_doc = False
    if retryable:
        had_session_doc = await db["lexi_sessions"].find_one({"session_id": session_id}) is not None
        # In neither store: the learner deleted the chat while it was being answered.
        if not had_session_doc and await lexi_store.get_session(session_id) is None:
            return SavedTurn(reply, story_context, False)
        _, (reply, is_new, replaced) = await asyncio.gather(
            save_facts(db, user_id, facts, since=since),
            _store_turn_once(
                db,
                session_id=session_id,
                user_id=user_id,
                user_message=user_message,
                assistant_message=assistant_message,
                unanswered=unanswered,
                create_session=not had_session_doc,
            ),
        )
        await _cache_turn_once(
            session_id, [user_message, {**assistant_message, "content": reply}], replaced
        )
        session_doc = await db["lexi_sessions"].find_one({"session_id": session_id})
        mongo_count = int((session_doc or {}).get("message_count") or 0) or None
    else:
        await asyncio.gather(
            save_facts(db, user_id, facts, since=since),
            append_lexi_messages(session_id, [user_message, assistant_message]),
            db["lexi_messages"].insert_many([
                mongo_message_doc(user_message, session_id, user_id),
                mongo_message_doc(assistant_message, session_id, user_id),
            ]),
            db["lexi_sessions"].update_one(
                {"session_id": session_id},
                session_turn_update(user_id, user_message["timestamp"], 2),
                upsert=True,
            ),
        )

    timestamp = user_message["timestamp"]
    cached = await lexi_store.get_session(session_id) or {}
    story = story_context or cached.get("story_context")
    await lexi_store.set_session(session_id, {
        "session_id": session_id,
        "user_id": user_id,
        "created_at": cached.get("created_at", timestamp),
        "updated_at": timestamp,
        "title": cached.get("title", "Lexi Chat"),
        "message_count": mongo_count or int(cached.get("message_count") or 0) + 2,
        "persona": cached.get("persona", "lexi"),
        "story_context": story,
    })
    # Deletion removes the session document first, so one still here now means a later delete
    # also takes everything written above; one gone means it may have run underneath us.
    if had_session_doc and await db["lexi_sessions"].find_one({"session_id": session_id}) is None:
        await db["lexi_messages"].delete_many({"session_id": session_id})
        await lexi_store.delete_session(session_id)
        await lexi_store.delete_messages(session_id)
        return SavedTurn(reply, story, False)
    return SavedTurn(reply, story, is_new)


# ─── Pipeline result ─────────────────────────────────────────────────────────
@dataclass
class PipelineResult:
    lexi_response: str
    user_text: str
    message_id: str
    session_id: str
    corrections: List["LexiCorrection"] = field(default_factory=list)
    linked_concepts: List[str] = field(default_factory=list)
    suggested_practice: Optional["LexiSuggestedPractice"] = None
    suggested_courses: List["LexiCourseSuggestion"] = field(default_factory=list)
    native_hint: Optional[str] = None
    scores: Optional[Dict[str, Any]] = None
    model_used: str = "trace-cag"
    story_ctx: Optional[str] = None
    audio_b64: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


async def run_lexi_pipeline(
    request: "LexiChatRequest",
    session_id: str,
    history: List[Dict[str, Any]],
    db: AsyncIOMotorDatabase,
    quota: Any,
    start_time: float,
    skip_tts: bool = False,
    claim: Optional[IdempotencyClaim] = None,
    saves: Optional[List["asyncio.Task[SavedTurn]"]] = None,
) -> PipelineResult:
    """Execute the full Lexi pipeline (STT → TraceCAG → TTS → persist) and return results.

    Shared by both the regular /chat and the streaming /stream endpoints so
    they don't duplicate this logic.
    """
    metadata: Dict[str, Any] = {"pipeline_steps": ["session_ready"]}

    turn_started_at = datetime.now(timezone.utc)

    # ── STT ──
    user_text = request.message
    if request.input_type == "voice" and request.audio_base64:
        transcript = await _transcribe_audio(request.audio_base64)
        if transcript:
            user_text = transcript
            metadata["pipeline_steps"].append("stt_complete")
            metadata["stt_transcript"] = transcript
        else:
            metadata["pipeline_steps"].append("stt_failed")

    # ── TraceCAG pipeline ──
    lexi_response = ""
    corrections: List[LexiCorrection] = []
    linked_concepts: List[str] = []
    suggested_practice: Optional[LexiSuggestedPractice] = None
    native_hint: Optional[str] = None
    scores: Optional[Dict[str, Any]] = None
    model_used = "trace-cag"
    observation_trace_result: Dict[str, Any] = {}
    suggested_courses: List[LexiCourseSuggestion] = []
    stated_facts: Dict[str, str] = {}
    effective_level = request.learner_level

    try:
        from api.services.orchestrator import get_orchestrator
        from api.utils.languages import iso_to_language_name

        # Run concurrently with orchestrator warmup — this Mongo lookup must
        # never add its own latency to the hot path the rest of this diff is
        # busy keeping non-blocking.
        recap_task = (
            asyncio.ensure_future(_build_session_recap(db, request.user_id, session_id))
            if not history
            else None
        )
        card_task = asyncio.ensure_future(
            _resolve_learner_card(request.user_id, user_text)
        )
        memory_task = asyncio.ensure_future(load_memory_block(db, request.user_id))
        orchestrator = await get_orchestrator()
        session_recap = await recap_task if recap_task else None
        card_ctx = await card_task
        learner_facts, suggested_courses = card_ctx.facts, list(card_ctx.courses)
        effective_level = card_ctx.profile.get("level", request.learner_level)
        memory_block = await memory_task
        graph_result = await orchestrator.process(
            user_input=user_text,
            session_id=session_id,
            user_id=request.user_id,
            learner_profile={
                "level": request.learner_level,
                "native_language": iso_to_language_name(request.native_language),
                **card_ctx.profile,
                "_profile_complete": card_ctx.resolved,
                **({"session_recap": session_recap} if session_recap else {}),
                **({"learner_facts": learner_facts} if learner_facts else {}),
                **({"memory": memory_block} if memory_block else {}),
            },
            conversation_history=history,
            # A cached reply would report yesterday's XP, streak or level as if
            # it were current — personal facts age, the tutoring around them
            # does not.
            **({"cache_policy": "off"} if learner_facts or memory_block else {}),
        )
        lexi_response = graph_result.get("tutor_response", "")
        from api.services.trace_cag.nodes_v2 import is_pedagogical_error

        for c in graph_result.get("corrections", []):
            span = c.get("error", "")
            corr = c.get("correction", "")
            err_type = c.get("type", "")
            if not is_pedagogical_error(span, corr, err_type):
                continue
            corrections.append(LexiCorrection(
                error_span=span,
                correction=corr,
                error_type=err_type,
                explanation=c.get("explanation", ""),
            ))
        linked_concepts = graph_result.get("linked_concepts", [])
        stated_facts = dict(graph_result.get("learner_facts_stated") or {})
        suggested_practice = _build_suggested_practice(
            graph_result.get("weak_concepts", []), bool(corrections)
        )
        native_hint = graph_result.get("native_hint")
        scores = graph_result.get("scores") if graph_result.get("diagnosis_graded", True) else None
        metadata["pipeline_steps"].append("trace-cag_complete")
        metadata["trace-cag_metadata"] = graph_result.get("metadata", {})
        models_used = graph_result.get("metadata", {}).get("models_used", ["trace-cag"])
        model_used = SAFE_RESPONSE_MODEL if "safe_tutor_fallback" in models_used else ", ".join(models_used)
        observation_trace_result = graph_result

    except Exception as e:
        logger.error("TraceCAG hard failure in Lexi pipeline (primary): %s", e)
        metadata["pipeline_steps"].append("trace-cag_failed_primary")
        try:
            from api.services.orchestrator import get_orchestrator
            from api.utils.languages import iso_to_language_name

            orchestrator = await get_orchestrator()
            retry_result = await orchestrator.process(
                user_input=user_text,
                session_id=session_id,
                user_id=request.user_id,
                learner_profile={
                    "level": request.learner_level,
                    "native_language": iso_to_language_name(request.native_language),
                },
                conversation_history=[],
                cache_policy="off",
                retrieval_policy="rapid",
                diagnosis_policy="rules",
                generation_policy="auto",
            )
            lexi_response = str(retry_result.get("tutor_response") or "").strip()
            if not lexi_response:
                raise RuntimeError("TraceCAG degraded retry returned empty tutor_response")
            retry_meta = retry_result.get("metadata", {}) or {}
            metadata["pipeline_steps"].append("trace-cag_retry_complete")
            metadata["trace-cag_metadata"] = {
                **retry_meta,
                "fallback_used": True,
                "retry_mode": "trace-cag_degraded",
                "primary_error": str(e),
            }
            models_used = retry_meta.get("models_used", ["trace-cag_retry"])
            model_used = SAFE_RESPONSE_MODEL if "safe_tutor_fallback" in models_used else ", ".join(models_used)
            observation_trace_result = retry_result
        except Exception as retry_err:
            logger.error("TraceCAG hard failure in Lexi pipeline (degraded retry): %s", retry_err)
            metadata["pipeline_steps"].append("trace-cag_failed_hard")
            metadata["trace-cag_metadata"] = {
                "fallback_used": True,
                "primary_error": str(e),
                "retry_error": str(retry_err),
            }
            lexi_response = SAFE_FIXED_RESPONSE
            model_used = SAFE_RESPONSE_MODEL

    # ── Guards ──
    story_ctx = request.story_context
    if not story_ctx:
        _pre_sess = await lexi_store.get_session(session_id)
        if _pre_sess:
            story_ctx = _pre_sess.get("story_context")

    if not lexi_response:
        lexi_response = SAFE_FIXED_RESPONSE
        model_used = SAFE_RESPONSE_MODEL
        metadata["pipeline_steps"].append("trace-cag_empty_response_guard")

    lexi_response = _sanitize_lexi_response(
        lexi_response,
        expected_language=request.native_language,
    )
    metadata["model_used"] = model_used
    metadata.update(await settle_unanswered_turn(request.user_id, model_used, start_time))

    # ── Persist messages (before TTS, so nothing slow sits between the reply and its record) ──
    if claim is not None and not await lexi_idempotency_store.renew(claim):
        raise HTTPException(status_code=409, detail="Chat request lease expired")
    user_message, assistant_message = turn_messages(claim, user_text, lexi_response)
    message_id = assistant_message["id"]
    save = _detach(asyncio.wait_for(
        persist_lexi_turn(
            db,
            session_id=session_id,
            user_id=request.user_id,
            user_message=user_message,
            assistant_message=assistant_message,
            facts=stated_facts,
            since=turn_started_at,
            story_context=story_ctx,
            retryable=claim is not None,
            unanswered=model_used == SAFE_RESPONSE_MODEL,
        ),
        timeout=CHAT_PERSIST_TIMEOUT_S,
    ))
    if saves is not None:
        saves.append(save)
    saved = await asyncio.shield(save)
    lexi_response, story_ctx = saved.reply, saved.story_context

    # ── TTS ──
    audio_b64: Optional[str] = None
    if request.enable_tts and not skip_tts:
        tts_timeout_s = env_float("LEXI_TTS_TIMEOUT_SECONDS", 8.0, minimum=0.5)
        try:
            audio_b64 = await asyncio.wait_for(
                _synthesize_tts(lexi_response),
                timeout=tts_timeout_s,
            )
            metadata["pipeline_steps"].append("tts_complete" if audio_b64 else "tts_skipped")
        except asyncio.TimeoutError:
            logger.warning("Lexi TTS timed out after %.1fs", tts_timeout_s)
            metadata["pipeline_steps"].append("tts_timeout")

    async def _write_conv_cache():
        try:
            from api.core.redis_client import ConversationCache, RedisClient
            _redis_inst = await RedisClient.get_instance()
            _conv_cache = ConversationCache(_redis_inst)
            await _conv_cache.add_turn(
                session_id=session_id,
                user_message=user_text,
                ai_response=lexi_response,
                metadata={
                    "model": model_used,
                    "scores": scores,
                    "latency_ms": int((time.time() - start_time) * 1000),
                },
            )
        except Exception as _cc_err:
            logger.debug(f"ConversationCache write skipped: {_cc_err}")

    if saved.is_new:
        await _write_conv_cache()

    try:
        from api.services.learner_observation_spool import persist_trace_observations

        metadata.update(
            await persist_trace_observations(
                user_id=request.user_id,
                session_id=session_id,
                turn_id=user_message["id"],
                trace_result=observation_trace_result,
                skill=_turn_skill(request.input_type),
                difficulty_level=effective_level,
                learner_text=user_text,
            )
        )
    except Exception as observation_err:
        logger.error(
            "Lexi learner observation durability degraded: %s",
            type(observation_err).__name__,
        )
        metadata["observation_durability_degraded"] = True

    total_ms = int((time.time() - start_time) * 1000)
    metadata["latency_ms"] = total_ms
    metadata["quota"] = {
        "rpm_used": quota.rpm_used,
        "rpm_limit": quota.rpm_limit,
        "rpd_used": quota.rpd_used,
        "rpd_limit": quota.rpd_limit,
        "tpm_used": quota.tpm_used,
        "tpm_limit": quota.tpm_limit,
        "tpd_used": quota.tpd_used,
        "tpd_limit": quota.tpd_limit,
    }
    logger.info(
        f"Lexi pipeline complete — {total_ms}ms, model: {model_used}, "
        f"steps: {metadata['pipeline_steps']}"
    )

    return PipelineResult(
        lexi_response=lexi_response,
        user_text=user_text,
        message_id=message_id,
        session_id=session_id,
        corrections=corrections,
        linked_concepts=linked_concepts,
        suggested_practice=suggested_practice,
        suggested_courses=suggested_courses,
        native_hint=native_hint,
        scores=scores,
        model_used=model_used,
        story_ctx=story_ctx,
        audio_b64=audio_b64,
        metadata=metadata,
    )


def _graphless_state(
    *,
    user_text: str,
    session_id: str,
    request: "LexiChatRequest",
    learner_profile: Dict[str, Any],
    history: List[Dict[str, Any]],
    reason: str,
) -> Dict[str, Any]:
    """State for a turn whose graph failed: persona, learner and history are known, nothing was graded.

    `degraded_reason` marks it so the caller records no score, evidence or cache entry for it.
    """
    from api.services.trace_cag.state import create_initial_state

    state: Dict[str, Any] = dict(create_initial_state(
        user_input=user_text,
        session_id=session_id,
        user_id=request.user_id,
        input_type=request.input_type,
        learner_profile=learner_profile,
        cache_policy="off",
        generation_policy="skip",
    ))
    state.update(
        conversation_history=history,
        diagnosis_confidence=0.0,
        path="degraded",
        error=reason,
        degraded_reason=reason,
        diagnosis_graded=False,
    )
    return state


async def stream_lexi_chat(
    request: "LexiChatRequest",
    session_id: str,
    prechecked_history: Optional[List[Dict[str, Any]]],
    quota: Any,
    start_time: float,
    request_id: str,
    current_user: AuthenticatedUser,
    db: AsyncIOMotorDatabase,
    claim: Optional[IdempotencyClaim] = None,
    pre_handler_ms: Optional[int] = None,
) -> AsyncGenerator[str, None]:
    """SSE generator for the streaming Lexi chat pipeline. See lexi_stream_chat
    route docstring for the event sequence (thinking/heartbeat/chunk/done/error).
    """
    saves: List["asyncio.Task[SavedTurn]"] = []
    try:
        async for event in _stream_lexi_chat(
            request, session_id, prechecked_history, quota, start_time,
            request_id, current_user, db, claim, saves, pre_handler_ms,
        ):
            yield event
    finally:
        if claim is not None:
            await release_claim(claim, saves)


async def replay_lexi_stream(response: Dict[str, Any]) -> AsyncGenerator[str, None]:
    """A stored answer, replayed in the same SSE shape a live /stream ends with."""
    yield f"event: chunk\ndata: {json.dumps({'text': response.get('lexi_response', '')})}\n\n"
    yield f"event: done\ndata: {json.dumps(response)}\n\n"


async def _stream_lexi_chat(
    request: "LexiChatRequest",
    session_id: str,
    prechecked_history: Optional[List[Dict[str, Any]]],
    quota: Any,
    start_time: float,
    request_id: str,
    current_user: AuthenticatedUser,
    db: AsyncIOMotorDatabase,
    claim: Optional[IdempotencyClaim],
    saves: List["asyncio.Task[SavedTurn]"],
    pre_handler_ms: Optional[int] = None,
) -> AsyncGenerator[str, None]:
    from api.core.audit_emitter import emit_ai_audit_event
    from api.services.orchestrator import get_orchestrator
    from api.services.trace_cag.nodes_v2 import build_generation_prompt, stream_llm_tokens
    from api.services.trace_cag.evaluation_agent import EvaluationAgent
    from api.utils.languages import iso_to_language_name

    user_text = request.message
    turn_started_at = datetime.now(timezone.utc)

    # 1. Open the SSE response before touching Redis/Mongo. This prevents a
    # degraded session store from holding the HTTP response until the edge
    # proxy returns a 504.
    yield "event: thinking\ndata: {}\n\n"

    # 2. Session management. Keep sending data events while Redis/Mongo is
    # slow so Cloudflare and nginx do not treat the stream as idle.
    if prechecked_history is not None:
        history = prechecked_history
    else:
        async def _prepare_session() -> List[Dict[str, Any]]:
            await create_lexi_session_for_user(
                session_id=session_id,
                user_id=request.user_id,
                story_context=request.story_context,
                db=db,
            )
            return []

        session_task = asyncio.create_task(_prepare_session())
        loop = asyncio.get_running_loop()
        session_timeout_s = env_float(
            "LEXI_STREAM_SESSION_TIMEOUT_SECONDS",
            15.0,
            minimum=HEARTBEAT_INTERVAL_S,
        )
        session_deadline = loop.time() + session_timeout_s
        while not session_task.done():
            if loop.time() >= session_deadline:
                session_task.cancel()
                with suppress(asyncio.CancelledError):
                    await session_task
                logger.error(
                    "Lexi /stream session preparation timed out after %.1fs",
                    session_timeout_s,
                )
                yield (
                    f"event: error\ndata: "
                    f"{json.dumps({'error': 'Chat session service is temporarily unavailable.'})}\n\n"
                )
                return
            try:
                await asyncio.wait_for(
                    asyncio.shield(session_task),
                    timeout=HEARTBEAT_INTERVAL_S,
                )
            except asyncio.TimeoutError:
                yield "event: heartbeat\ndata: {}\n\n"
            except Exception:
                break

        try:
            history = await session_task
        except Exception as exc:
            logger.error("Lexi /stream session preparation error: %s", exc)
            yield (
                f"event: error\ndata: "
                f"{json.dumps({'error': 'Chat session service is temporarily unavailable.'})}\n\n"
            )
            return

    # 3. Context preparation — KG + diagnose + retrieve, NO LLM generation.
    #    Heartbeat pings keep the SSE connection alive while this runs.
    #    get_orchestrator() may block on cold start (model loading); run it as
    #    a task so we can keep pinging while it initialises.
    effective_level = request.learner_level
    learner_profile: Dict[str, Any] = {
        "level": request.learner_level,
        "native_language": iso_to_language_name(request.native_language),
    }
    suggested_courses: List[LexiCourseSuggestion] = []
    cache_bypass = ""
    try:
        orch_task = asyncio.create_task(get_orchestrator())
        # Started alongside orchestrator warmup (not after) — this Mongo
        # lookup must never add its own latency to the streaming hot path.
        recap_task = (
            asyncio.create_task(_build_session_recap(db, request.user_id, session_id))
            if not history
            else None
        )
        card_task = asyncio.create_task(
            _resolve_learner_card(request.user_id, user_text)
        )
        memory_task = asyncio.create_task(load_memory_block(db, request.user_id))
        loop = asyncio.get_running_loop()
        orch_deadline = loop.time() + 45.0  # Reduced from 60s: total must fit within Cloudflare's 100s proxy timeout
        while not orch_task.done():
            if loop.time() >= orch_deadline:
                orch_task.cancel()
                yield (
                    f"event: error\ndata: "
                    f"{json.dumps({'error': 'Service is starting up. Please try again.'})}\n\n"
                )
                return
            try:
                await asyncio.wait_for(asyncio.shield(orch_task), timeout=HEARTBEAT_INTERVAL_S)
            except asyncio.TimeoutError:
                # Use proper SSE data event (not comment) — Cloudflare flushes data events
                # immediately but may buffer SSE comment lines (`: ping`).
                yield "event: heartbeat\ndata: {}\n\n"
            except Exception:
                break
        # The learner's context first: it is also what a turn without the graph replies from.
        session_recap = await recap_task if recap_task else None
        card_ctx = await card_task
        learner_facts, suggested_courses = card_ctx.facts, list(card_ctx.courses)
        effective_level = card_ctx.profile.get("level", request.learner_level)
        memory_block = await memory_task
        cache_bypass = "facts" if learner_facts else ("memory" if memory_block else "")
        learner_profile.update({
            **card_ctx.profile,
            "_profile_complete": card_ctx.resolved,
            **({"session_recap": session_recap} if session_recap else {}),
            **({"learner_facts": learner_facts} if learner_facts else {}),
            **({"memory": memory_block} if memory_block else {}),
        })
        orchestrator = await orch_task
        ctx_task = asyncio.create_task(
            orchestrator.pipeline.analyze_for_streaming(
                user_input=user_text,
                session_id=session_id,
                user_id=request.user_id,
                learner_profile=dict(learner_profile),
                conversation_history=history,
                # See run_lexi_pipeline: a cached reply would report stale XP,
                # streak or level as if it were current.
                **({"cache_policy": "off"} if learner_facts or memory_block else {}),
                defer_turn_metrics=True,
            )
        )

        loop = asyncio.get_running_loop()
        ctx_deadline = loop.time() + CONTEXT_DEADLINE_S
        while not ctx_task.done():
            if loop.time() >= ctx_deadline:
                ctx_task.cancel()
                raise asyncio.TimeoutError("context prep deadline exceeded")
            try:
                await asyncio.wait_for(
                    asyncio.shield(ctx_task), timeout=HEARTBEAT_INTERVAL_S
                )
            except asyncio.TimeoutError:
                # Use proper SSE data event — Cloudflare flushes data events immediately
                yield "event: heartbeat\ndata: {}\n\n"
            except Exception:
                break

        raw_state = await ctx_task

    except Exception as exc:
        # An error event would only make the app resend the turn to /chat, which runs the same failing graph.
        logger.exception("Lexi /stream context prep failed; replying without the graph")
        raw_state = _graphless_state(
            user_text=user_text,
            session_id=session_id,
            request=request,
            learner_profile=learner_profile,
            history=history,
            reason=type(exc).__name__,
        )

    degraded_reason = str(raw_state.get("degraded_reason") or "")
    if degraded_reason:
        try:
            from api.services.telemetry import get_telemetry

            get_telemetry().increment_counter("lexi_stream_degraded_total")
        except Exception as telemetry_err:
            logger.debug("Lexi degraded counter skipped: %s", telemetry_err)

    # Extract corrections / concepts / scores from pipeline state
    from api.services.trace_cag.nodes_v2 import is_pedagogical_error

    diag_errors = [
        e for e in (raw_state.get("diagnosis_errors") or [])
        if is_pedagogical_error(e.get("span"), e.get("correction"), e.get("type"))
    ]
    from api.core.redis_client import record_learner_errors
    await record_learner_errors(request.user_id, diag_errors)
    corrections = [
        LexiCorrection(
            error_span=str(e.get("span") or ""),
            correction=str(e.get("correction") or ""),
            error_type=str(e.get("type") or ""),
            explanation=str(e.get("explanation") or ""),
        )
        for e in diag_errors
    ]
    linked_concepts = list(raw_state.get("kg_seed_concepts") or [])
    suggested_practice = _build_suggested_practice(
        list(raw_state.get("diagnosis_root_causes") or []), bool(corrections)
    )
    native_hint = raw_state.get("native_hint")
    grammar_score = float(raw_state.get("grammar_score") or 0.8)
    fluency_score = float(raw_state.get("fluency_score") or 0.8)
    vocab_level = str(raw_state.get("vocabulary_level") or "B1")

    lexi_response = ""
    model_used = "stream_llm"
    first_token_at: Optional[float] = None
    first_chunk_at: Optional[float] = None
    provider_info: dict = {}
    cache_hit = bool(raw_state.get("cache_hit")) and bool(raw_state.get("tutor_response"))
    # The graph ended at ask_clarify: its question is the answer, and no context was retrieved for an LLM.
    clarification = (
        not cache_hit and raw_state.get("strategy") == "ask" and bool(raw_state.get("tutor_response"))
    )

    async def _save_turn(
        user_message: Dict[str, Any], assistant_message: Dict[str, Any], unanswered: bool
    ) -> SavedTurn:
        if claim is not None:
            try:
                renewed = await lexi_idempotency_store.renew(claim)
            except HTTPException as exc:
                raise _LeaseLost("Chat replay service unavailable") from exc
            if not renewed:
                raise _LeaseLost("Chat request lease expired")
        try:
            return await asyncio.wait_for(
                persist_lexi_turn(
                    db,
                    session_id=session_id,
                    user_id=request.user_id,
                    user_message=user_message,
                    assistant_message=assistant_message,
                    facts=raw_state.get("diagnosis_facts") or {},
                    since=turn_started_at,
                    story_context=request.story_context,
                    retryable=claim is not None,
                    unanswered=unanswered,
                ),
                timeout=STREAM_PERSIST_TIMEOUT_S,
            )
        except Exception as persist_err:
            logger.error(
                "Lexi stream persist failed for session %s: %s",
                session_id,
                type(persist_err).__name__,
                exc_info=persist_err,
            )
            raise

    def _start_save(reply: str, unanswered: bool = False) -> Tuple[str, str]:
        # Called as soon as the reply is whole and before its last chunks go out,
        # so no disconnect can reach the turn first.
        user_message, assistant_message = turn_messages(claim, user_text, reply)
        saves.append(_detach(_save_turn(user_message, assistant_message, unanswered)))
        return user_message["id"], assistant_message["id"]

    turn_ids: Optional[Tuple[str, str]] = None

    # 3. Token streaming
    if cache_hit or clarification:
        # Already answered: deliver words quickly — no LLM round-trip needed.
        lexi_response = _sanitize_lexi_response(
            str(raw_state["tutor_response"]),
            expected_language=request.native_language,
        )
        model_used = "trace-cag_clarify" if clarification else f"cached_{raw_state.get('cache_layer', 'L0')}"
        first_token_at = first_chunk_at = time.time()
        turn_ids = _start_save(lexi_response)
        for text in chunk_texts(lexi_response, False):
            yield _chunk_event(text)
            await asyncio.sleep(0.012)
    else:
        # Cache miss: release the cleaned text of a prefix as soon as the final
        # cleanup can no longer rewrite it (see lexi_reply_stream). `lexi_response`
        # is still the cleanup of the whole text, so `done` and storage are unchanged.
        try:
            system_prompt, llm_messages = build_generation_prompt(raw_state)
            streamer = ReplyStreamer(expected_language=request.native_language)
            async for token in stream_llm_tokens(
                system_prompt=system_prompt,
                messages=llm_messages,
                user_input=user_text,
                provider_info=provider_info,
            ):
                first_token_at = first_token_at or time.time()
                for text in streamer.feed(token):
                    first_chunk_at = first_chunk_at or time.time()
                    yield _chunk_event(text)
            lexi_response, tail = streamer.finish()
            if lexi_response:
                turn_ids = _start_save(lexi_response)
            for text in tail:
                first_chunk_at = first_chunk_at or time.time()
                yield _chunk_event(text)
        except Exception as gen_err:
            logger.error("Lexi /stream LLM generation error: %s", gen_err)

        if not lexi_response:
            lexi_response = SAFE_FIXED_RESPONSE
            model_used = SAFE_RESPONSE_MODEL
        else:
            # Reflects whichever provider actually served the tokens (Groq can
            # fail mid-stream and fall back to Gemini) instead of guessing from
            # GROQ_API_KEY's presence, which stays true even when Groq is down.
            model_used = f"{provider_info.get('provider', 'unknown')}/{provider_info.get('model', 'unknown')}"

    if turn_ids is None:
        turn_ids = _start_save(lexi_response, model_used == SAFE_RESPONSE_MODEL)
    user_message_id, message_id = turn_ids

    reply_done_at = time.time()
    unanswered_meta = await settle_unanswered_turn(request.user_id, model_used, start_time)
    generation_attempted = not cache_hit and not clarification
    replied_fresh = generation_attempted and bool(lexi_response) and model_used != "trace-cag_safe_response"

    if provider_info.get("truncated"):
        logger.warning(
            "Lexi /stream reply cut short by %s mid-stream; not caching it",
            provider_info.get("provider"),
        )
    if replied_fresh and not degraded_reason and not provider_info.get("truncated"):
        try:
            from api.services.trace_cag.benchmark.ranking import _update_ranker_from_generation
            from api.services.trace_cag.cache_utils import _write_cache_entry
            from api.services.trace_cag.generate import _state_with_policy_dependency, cache_write_allowed

            overall_for_cache = EvaluationAgent.compute_overall_score(
                grammar_score, fluency_score, vocab_level
            )
            _update_ranker_from_generation(
                question=user_text,
                response=lexi_response,
                retrieval_trace=list(raw_state.get("retrieval_trace") or []),
            )
            if raw_state.get("cache_policy", "on") == "on" and cache_write_allowed(raw_state):
                await _write_cache_entry(
                    _state_with_policy_dependency(raw_state),
                    lexi_response,
                    str(raw_state.get("strategy") or "feedback"),
                    diag_errors,
                    overall_for_cache,
                    str(raw_state.get("retrieved_context") or ""),
                    model_used=model_used,
                )
        except Exception as side_effect_err:
            logger.debug("Lexi stream cache/ranker side effect skipped: %s", side_effect_err)

    # 4. The save started when the reply was complete; wait for it before TTS.
    story_ctx = request.story_context
    persistence_degraded = False
    try:
        saved = await asyncio.shield(saves[0])
        lexi_response, story_ctx = saved.reply, saved.story_context
    except _LeaseLost as exc:
        yield f"event: error\ndata: {json.dumps({'error': str(exc)}, separators=(',', ':'))}\n\n"
        return
    except Exception:
        # Logged by the save itself. The reply is already on the wire, so this cannot fail
        # the turn — but `done` carries a message_id that may not exist in Mongo or Redis.
        persistence_degraded = True

    # 5. TTS synthesis — after all chunks so TTFB is unaffected
    audio_b64: Optional[str] = None
    if request.enable_tts:
        try:
            audio_b64 = await asyncio.wait_for(
                _synthesize_tts(lexi_response), timeout=8.0
            )
        except Exception as tts_err:
            logger.warning("Lexi stream TTS failed: %s", tts_err)

    observation_meta: Dict[str, Any] = {}
    try:
        from api.services.learner_observation_spool import persist_trace_observations

        observation_meta = await persist_trace_observations(
            user_id=request.user_id,
            session_id=session_id,
            turn_id=user_message_id,
            trace_result=raw_state,
            skill=_turn_skill(request.input_type),
            difficulty_level=effective_level,
        )
    except Exception as observation_err:
        logger.error(
            "Lexi stream learner observation durability degraded: %s",
            type(observation_err).__name__,
        )
        observation_meta = {"observation_durability_degraded": True}

    # 6. Done event
    overall_score = EvaluationAgent.compute_overall_score(
        grammar_score, fluency_score, vocab_level
    )
    scores = None if raw_state.get("diagnosis_graded") is False else {
        "fluency": fluency_score,
        "grammar": grammar_score,
        "overall": overall_score,
        "vocabulary_level": vocab_level,
    }
    total_ms = int((time.time() - start_time) * 1000)
    from api.services.trace_cag import turn_metrics
    from api.services.trace_cag.cache_utils import _token_f1

    turn_cost = _turn_usage(
        raw_state.get("diagnosis_usage") or {},
        provider_info.get("usage") or {},
        diagnosis_billed=any(str(model).startswith("groq/") for model in raw_state.get("models_used") or []),
        generation_attempted=generation_attempted,
    )
    shadow = str(raw_state.get("l1_shadow_response") or "")
    stream_meta = {
        # Until the last word reached the client; latency_ms also holds TTS and persistence.
        "reply_ms": int((reply_done_at - start_time) * 1000),
        "ttft_ms": int((first_token_at - start_time) * 1000) if first_token_at else None,
        "first_chunk_ms": int((first_chunk_at - start_time) * 1000) if first_chunk_at else None,
        # The handler's clock starts after body parsing, auth and middleware; this is what came before it.
        "pre_handler_ms": pre_handler_ms,
        "usage": turn_cost,
        "cache_layer": str(raw_state.get("cache_layer") or "L0") if cache_hit else "none",
        "cache_bypass": cache_bypass or str(raw_state.get("cache_bypass") or ""),
        # Only a real reply is something the shadow answer can be measured against.
        "l1_shadow_f1": round(_token_f1(shadow, lexi_response), 3) if shadow and replied_fresh else None,
    }
    turn_metrics.record_turn_metrics({
        **raw_state,
        **stream_meta,
        "latency_ms": stream_meta["reply_ms"],
        "error": bool(raw_state.get("error")) or model_used == "trace-cag_safe_response",
        # The functional fallback above uses a bool; bypass/degraded turns never
        # observed the cache and must stay outside its measured denominator.
        "cache_hit": (None if raw_state.get("degraded_reason") or raw_state.get("error")
                      or raw_state.get("cache_policy") == "off" or stream_meta["cache_bypass"]
                      else raw_state.get("cache_hit")),
        "prompt_tokens": turn_cost["prompt_tokens"],
        "completion_tokens": turn_cost["completion_tokens"],
        "cached_tokens": turn_cost["cached_tokens"],
        "usage_source": turn_cost["source"],
        "generation_policy": "stream",
        "models_used": [*(raw_state.get("models_used") or []), model_used],
    })
    done = {
        "message_id": message_id,
        "session_id": session_id,
        "lexi_response": lexi_response,
        "corrections": [
            {
                "error_span": c.error_span,
                "correction": c.correction,
                "error_type": c.error_type,
                "explanation": c.explanation,
            }
            for c in corrections
        ],
        "linked_concepts": linked_concepts,
        "concept_labels": concept_labels(linked_concepts),
        "suggested_practice": (
            suggested_practice.model_dump() if suggested_practice else None
        ),
        "suggested_courses": [course.model_dump() for course in suggested_courses],
        "native_hint": native_hint,
        "scores": scores,
        "story_context": story_ctx,
        "audio_base64": audio_b64,
        "metadata": {
            "latency_ms": total_ms,
            "model_used": model_used,
            "cache_hit": cache_hit,
            **({"degraded": degraded_reason} if degraded_reason else {}),
            **({"busy": True} if provider_info.get("busy") else {}),
            **unanswered_meta,
            **stream_meta,
            **({"persistence_degraded": True} if persistence_degraded else {}),
            **({"truncated": True} if provider_info.get("truncated") else {}),
            **observation_meta,
            "quota": {
                "rpm_used": quota.rpm_used,
                "rpm_limit": quota.rpm_limit,
                "rpd_used": quota.rpd_used,
                "rpd_limit": quota.rpd_limit,
            },
        },
    }
    # Stored before `done` goes out: a client that drops here retries the same key
    # (through /chat or /stream) and must get this answer, not a second turn. A
    # turn that did not persist is not remembered, so its retry can store one.
    if claim is not None and not persistence_degraded:
        try:
            await remember_response(
                claim=claim,
                response=LexiChatResponse(**done).model_dump(),
                model_used=model_used,
            )
        except Exception as exc:
            logger.warning("Lexi /stream idempotency store failed: %s", exc)
    yield f"event: done\ndata: {json.dumps(done)}\n\n"

    logger.info(
        "Lexi /stream complete — %dms, model: %s, cache_hit: %s",
        total_ms, model_used, cache_hit,
    )
    await emit_ai_audit_event({
        "request_id": request_id,
        "user_id": current_user.user_id,
        "endpoint": "lexi.stream",
        "status": audit_status(model_used),
        "session_id": session_id,
        "model_used": model_used,
        "latency_ms": total_ms,
        "quota": {"rpm_used": quota.rpm_used, "rpm_limit": quota.rpm_limit},
    })
