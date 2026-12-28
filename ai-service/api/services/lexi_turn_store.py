"""Lexi sessions and saved turns: ownership, idempotency claims, and writing each turn once."""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import (
    Any,
    Coroutine,
    Dict,
    List,
    NamedTuple,
    Optional,
    Tuple,
)

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo.errors import DuplicateKeyError

from api.core.auth import AuthenticatedUser, assert_session_owner
from api.services.lexi_chat_schemas import LexiChatRequest
from api.services.lexi_idempotency_store import (
    IdempotencyClaim,
    LexiIdempotencyStore,
    get_lexi_idempotency_store,
)
from api.services.lexi_memory import save_facts
from api.services.lexi_session_store import LexiSessionStore, get_lexi_store
from api.utils.cursor import to_iso_timestamp

logger = logging.getLogger(__name__)

lexi_store: LexiSessionStore = get_lexi_store()


lexi_idempotency_store: LexiIdempotencyStore = get_lexi_idempotency_store()


SAFE_RESPONSE_MODEL = "trace-cag_safe_response"


# /chat has nothing on the wire yet, so a slow save is worth waiting for longer.
CHAT_PERSIST_TIMEOUT_S = 15.0


# Turn ids a session remembers as counted, so a retried save cannot count one twice.
COUNTED_TURNS_KEPT = 50


# The event loop holds tasks weakly; a save must outlive a request that was cancelled.
_detached: set["asyncio.Future[Any]"] = set()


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
