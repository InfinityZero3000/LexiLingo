"""A finished Lexi turn survives the client leaving, and a retry of it is stored once."""

import asyncio
import copy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec

import anyio
import pytest
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo.errors import DuplicateKeyError

import api.core.audit_emitter as audit_mod
import api.core.redis_client as redis_mod
import api.services.learner_observation_spool as spool_mod
import api.services.lexi_chat_service as svc
from api.services import lexi_chat_schemas
from api.services import lexi_turn_hints
from api.services import lexi_turn_store
import api.services.orchestrator as orch_mod
import api.services.trace_cag.benchmark.ranking as ranking_mod
from api.services.trace_cag import cache_store
import api.services.trace_cag.nodes_v2 as nodes_mod
from api.core.auth import AuthenticatedUser
from api.core.quota_guard import QuotaDecision
from api.services.lexi_idempotency_store import LexiIdempotencyStore
from api.services.lexi_session_store import LexiSessionStore
from api.services.trace_cag.graph import TraceCAGPipeline

USER = AuthenticatedUser(user_id="u1", claims={})


def _matches(doc, query):
    for key, want in query.items():
        have = doc.get(key)
        if isinstance(want, dict) and "$ne" in want:
            if want["$ne"] == have or (isinstance(have, list) and want["$ne"] in have):
                return False
        elif have != want:
            return False
    return True


def _collection():
    """The slice of Mongo a turn writes through, on the real Motor method names."""
    docs = []

    async def update_one(query, update, upsert=False):
        doc = next((d for d in docs if _matches(d, query)), None)
        if update.get("$setOnInsert", {}).get("role") == "user":
            await asyncio.sleep(0.02)  # a slow question must still be stored first
            doc = next((d for d in docs if _matches(d, query)), None)
        inserted = doc is None and upsert
        if inserted:
            doc = {k: v for k, v in query.items() if not isinstance(v, dict)}
            doc.update(copy.deepcopy(update.get("$setOnInsert", {})))
            docs.append(doc)
        if doc is None:
            return SimpleNamespace(upserted_id=None, modified_count=0)
        doc.update(update.get("$set", {}))
        for key, value in update.get("$inc", {}).items():
            doc[key] = doc.get(key, 0) + value
        for key in update.get("$unset", {}):
            doc.pop(key, None)
        for key, value in update.get("$push", {}).items():
            doc[key] = (doc.get(key, []) + value["$each"])[value["$slice"]:]
        return SimpleNamespace(upserted_id=len(docs) if inserted else None, modified_count=0 if inserted else 1)

    async def insert_many(new):
        for doc in new:
            if any(d.get("id") == doc["id"] for d in docs):
                raise DuplicateKeyError("lexi_messages_session_id_uq")
            docs.append(dict(doc))

    async def find_one(query, **_):
        return next((dict(d) for d in docs if _matches(d, query)), None)

    async def delete_one(query):
        doc = next((d for d in docs if _matches(d, query)), None)
        if doc is not None:
            docs.remove(doc)

    async def delete_many(query):
        docs[:] = [d for d in docs if not _matches(d, query)]

    collection = MagicMock(spec=AsyncIOMotorCollection)
    collection.delete_one = AsyncMock(side_effect=delete_one)
    collection.delete_many = AsyncMock(side_effect=delete_many)
    collection.update_one = AsyncMock(side_effect=update_one)
    collection.insert_many = AsyncMock(side_effect=insert_many)
    collection.find_one = AsyncMock(side_effect=find_one)
    collection.docs = docs
    return collection


@pytest.fixture
def rig(monkeypatch):
    collections = {name: _collection() for name in ("lexi_sessions", "lexi_messages", "lexi_user_memory")}
    db = MagicMock()
    db.__getitem__.side_effect = collections.__getitem__

    monkeypatch.setattr(LexiSessionStore, "_redis", create_autospec(LexiSessionStore._redis, return_value=None))
    monkeypatch.setattr(LexiIdempotencyStore, "_redis",
                        create_autospec(LexiIdempotencyStore._redis, return_value=None))
    store, idem = LexiSessionStore(), LexiIdempotencyStore()
    # The chat exists before the turn, in both stores.
    collections["lexi_sessions"].docs.append({"session_id": "s1", "user_id": "u1", "message_count": 0})
    store._local("s1", create=True).metadata = {"session_id": "s1", "user_id": "u1", "message_count": 0}
    monkeypatch.setattr(lexi_turn_store, "lexi_store", store)
    monkeypatch.setattr(lexi_turn_store, "lexi_idempotency_store", idem)
    monkeypatch.setattr(svc, "STREAM_PERSIST_TIMEOUT_S", 0.3, raising=False)

    rig = SimpleNamespace(
        db=db, store=store, idem=idem, tokens=["Hello", " there"], hang_tokens=False, raw_state={},
        sessions=collections["lexi_sessions"], messages=collections["lexi_messages"],
        tts_started=asyncio.Event(), tts_release=asyncio.Event(), tts_texts=[],
    )
    rig.tts_release.set()

    async def _tts(text):
        rig.tts_texts.append(text)
        rig.tts_started.set()
        await rig.tts_release.wait()
        return "QVVESU8="

    monkeypatch.setattr(svc, "_synthesize_tts", create_autospec(svc._synthesize_tts, side_effect=_tts))

    async def _analyze(*args, **kwargs):
        return {
            "diagnosis_errors": [], "grammar_score": 0.8, "fluency_score": 0.8, "vocabulary_level": "B1",
            "cache_hit": False, "cache_policy": "off", "retrieval_trace": [], **rig.raw_state,
        }

    pipeline = create_autospec(TraceCAGPipeline, instance=True)
    pipeline.analyze_for_streaming.side_effect = _analyze
    orchestrator = create_autospec(orch_mod.AIOrchestrator, instance=True)
    orchestrator.pipeline = pipeline

    async def _process(*args, **kwargs):
        return {"tutor_response": "".join(rig.tokens), "metadata": {"models_used": ["groq/m"]}}

    orchestrator.process.side_effect = _process

    async def _tokens(*, system_prompt, messages, user_input, max_tokens=512,
                      allow_gemini_fallback=True, provider_info=None):
        provider_info.update({"provider": "groq", "model": "m"})
        for token in rig.tokens:
            yield token
        if rig.hang_tokens:
            rig.tts_started.set()
            await asyncio.Event().wait()

    for mod, name, fake in [
        (orch_mod, "get_orchestrator", create_autospec(orch_mod.get_orchestrator, return_value=orchestrator)),
        (nodes_mod, "build_generation_prompt",
         create_autospec(nodes_mod.build_generation_prompt, return_value=("sys", []))),
        (nodes_mod, "stream_llm_tokens", create_autospec(nodes_mod.stream_llm_tokens, side_effect=_tokens)),
        (svc, "_resolve_learner_card",
         create_autospec(lexi_turn_hints._resolve_learner_card, return_value=lexi_turn_hints._CardContext())),
        (svc, "load_memory_block", create_autospec(svc.load_memory_block, return_value="")),
        (svc, "_build_session_recap", create_autospec(lexi_turn_hints._build_session_recap, return_value=None)),
        (cache_store, "_write_cache_entry", create_autospec(cache_store._write_cache_entry)),
        (ranking_mod, "_update_ranker_from_generation",
         create_autospec(ranking_mod._update_ranker_from_generation)),
        (audit_mod, "emit_ai_audit_event", create_autospec(audit_mod.emit_ai_audit_event)),
        (redis_mod.ConversationCache, "add_turn", create_autospec(redis_mod.ConversationCache.add_turn)),
        (spool_mod, "persist_trace_observations",
         create_autospec(spool_mod.persist_trace_observations, return_value={"observation_count": 0})),
    ]:
        monkeypatch.setattr(mod, name, fake)
    return rig


def _request():
    return lexi_chat_schemas.LexiChatRequest(user_id="u1", session_id="s1", message="hello")


def _quota():
    return QuotaDecision(
        allowed=True, rpm_used=1, rpd_used=1, rpm_limit=30, rpd_limit=500,
        tpm_used=0, tpd_used=0, tpm_limit=1000, tpd_limit=10000, backend_available=True,
    )


async def _claim(rig):
    claim = await rig.idem.replay_or_claim(
        user_id="u1", session_id="s1", idempotency_key="k1", request_hash="h",
    )
    assert isinstance(claim, svc.IdempotencyClaim)
    return claim


def _stream(rig, claim=None):
    return svc.stream_lexi_chat(
        request=_request(), session_id="s1", prechecked_history=[], quota=_quota(), start_time=0.0,
        request_id="r1", current_user=USER, db=rig.db, claim=claim,
    )


async def _collect(rig, claim=None):
    events = [event async for event in _stream(rig, claim)]
    done = next(e for e in events if e.startswith("event: done"))
    return [e.split("\n", 1)[0][7:] for e in events], json.loads(done.split("data: ", 1)[1])


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


async def _assert_one_turn(rig, reply="Hello there"):
    assert [(d["role"], d["content"]) for d in rig.messages.docs] == [("user", "hello"), ("assistant", reply)]
    assert {d["user_id"] for d in rig.messages.docs} == {"u1"}
    assert rig.messages.docs[0]["timestamp"] < rig.messages.docs[1]["timestamp"]
    assert [d["message_count"] for d in rig.sessions.docs] == [2]
    assert [m["content"] for m in await rig.store.get_messages("s1")] == ["hello", reply]
    assert (await rig.store.get_session("s1"))["message_count"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("claimed", [False, True])
async def test_cancel_during_tts_keeps_the_turn(rig, claimed):
    rig.tts_release.clear()
    claim = await _claim(rig) if claimed else None
    consumer = asyncio.create_task(_collect(rig, claim))
    await asyncio.wait_for(rig.tts_started.wait(), 2)
    consumer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consumer
    await _settle()

    await _assert_one_turn(rig)


@pytest.mark.asyncio
async def test_cancel_scope_disconnect_during_tts_keeps_the_turn_and_frees_the_key(rig):
    rig.tts_release.clear()
    claim = await _claim(rig)
    async with anyio.create_task_group() as group:
        group.start_soon(_collect, rig, claim)
        await asyncio.wait_for(rig.tts_started.wait(), 2)
        group.cancel_scope.cancel()
    await _settle()

    await _assert_one_turn(rig)
    await _claim(rig)


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", [False, True])
async def test_close_while_the_last_chunks_go_out_keeps_the_turn(rig, cached):
    if cached:
        rig.raw_state = {"cache_hit": True, "tutor_response": "Hello there"}
    else:
        rig.tokens = ["Hello"]
    stream = _stream(rig, await _claim(rig))
    while not (await stream.__anext__()).startswith("event: chunk"):
        pass
    await stream.aclose()
    await _settle()

    await _assert_one_turn(rig, "Hello there" if cached else "Hello")
    await _claim(rig)


@pytest.mark.asyncio
async def test_cancel_during_the_save_still_completes_it_then_frees_the_key(rig):
    saving, release = asyncio.Event(), asyncio.Event()
    write = rig.messages.update_one.side_effect
    insert = rig.messages.insert_many.side_effect

    def _slow(real):
        async def _call(*args, **kwargs):
            saving.set()
            await release.wait()
            return await real(*args, **kwargs)
        return _call

    rig.messages.update_one.side_effect = _slow(write)
    rig.messages.insert_many.side_effect = _slow(insert)
    consumer = asyncio.create_task(_collect(rig, await _claim(rig)))
    await asyncio.wait_for(saving.wait(), 2)
    consumer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consumer
    release.set()
    await _settle()

    await _assert_one_turn(rig)
    await _claim(rig)


@pytest.mark.asyncio
async def test_unfinished_generation_is_not_saved(rig):
    rig.hang_tokens = True
    consumer = asyncio.create_task(_collect(rig, await _claim(rig)))
    await asyncio.wait_for(rig.tts_started.wait(), 2)
    consumer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consumer
    await _settle()

    assert rig.messages.docs == []
    assert rig.sessions.docs[0]["message_count"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("stuck", ["after_count", "before_count"])
async def test_retry_after_a_timed_out_save_stores_one_turn(rig, monkeypatch, stuck):
    async def _hang(*args, **kwargs):
        await asyncio.Event().wait()

    with monkeypatch.context() as patch:
        if stuck == "after_count":
            patch.setattr(LexiSessionStore, "append_messages",
                          create_autospec(LexiSessionStore.append_messages, side_effect=_hang))
        else:
            patch.setattr(rig.sessions, "update_one", AsyncMock(side_effect=_hang))
        _, first = await _collect(rig, await _claim(rig))
    assert first["metadata"]["persistence_degraded"] is True
    assert len(rig.messages.docs) == 2

    rig.tokens = ["A different", " answer"]
    _, second = await _collect(rig, await _claim(rig))

    assert "persistence_degraded" not in second["metadata"]
    assert second["message_id"] == first["message_id"]
    assert second["lexi_response"] == "Hello there"
    assert rig.tts_texts[-1] == "Hello there"
    await _assert_one_turn(rig)
    replay = await rig.idem.replay_or_claim(
        user_id="u1", session_id="s1", idempotency_key="k1", request_hash="h",
    )
    assert replay["lexi_response"] == "Hello there"
    assert replay["audio_base64"] == "QVVESU8="


@pytest.mark.asyncio
async def test_a_real_answer_replaces_a_stored_apology(rig):
    rig.tokens = []
    await _collect(rig, await _claim(rig))
    rig.tokens = ["Hello", " there"]
    _, done = await _collect(rig, await _claim(rig))

    assert done["lexi_response"] == "Hello there"
    await _assert_one_turn(rig)


@pytest.mark.asyncio
async def test_turns_without_a_request_id_are_each_saved(rig):
    await _collect(rig)
    await _collect(rig)

    assert len(rig.messages.docs) == 4
    assert rig.sessions.docs[0]["message_count"] == 4
    assert len({d["id"] for d in rig.messages.docs}) == 4


@pytest.mark.asyncio
async def test_normal_stream_order_and_done_match_what_is_stored(rig):
    names, done = await _collect(rig, await _claim(rig))

    assert names[0] == "thinking" and names[-1] == "done"
    assert set(names[1:-1]) == {"chunk"}
    # `success` is the one field the stream never sent.
    assert set(lexi_chat_schemas.LexiChatResponse.model_fields) - {"success"} <= set(done)
    assert done["message_id"] == rig.messages.docs[1]["id"]
    assert done["audio_base64"] == "QVVESU8="
    await _assert_one_turn(rig)


def _pipeline(rig, claim):
    return svc.run_lexi_pipeline(
        request=_request(), session_id="s1", history=[], db=rig.db, quota=_quota(),
        start_time=0.0, claim=claim,
    )


@pytest.mark.asyncio
async def test_chat_is_saved_before_tts_and_a_retry_adds_nothing(rig):
    rig.tts_release.clear()
    claim = await _claim(rig)
    first = asyncio.create_task(_pipeline(rig, claim))
    await asyncio.wait_for(rig.tts_started.wait(), 2)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await _assert_one_turn(rig)
    await rig.idem.finish(claim)  # as the /chat route does in its `finally`

    rig.tts_release.set()
    rig.tokens = ["Another", " answer"]
    result = await _pipeline(rig, await _claim(rig))

    assert result.lexi_response == "Hello there"
    assert result.message_id == rig.messages.docs[1]["id"]
    await _assert_one_turn(rig)
    assert redis_mod.ConversationCache.add_turn.await_count == 0


def _by_time(rig):
    return [d["role"] for d in sorted(rig.messages.docs, key=lambda d: d["timestamp"])]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["claimed", "unclaimed", "voice"])
async def test_the_question_sorts_before_its_answer(rig, path):
    if path == "voice":
        await lexi_turn_store.persist_duplex_voice_turn(
            rig.db, session_id="s1", user_id="u1", turn_id="t1", user_text="hello", assistant_text="Hi",
        )
    else:
        await _collect(rig, await _claim(rig) if path == "claimed" else None)

    stamps = [d["timestamp"] for d in rig.messages.docs]
    assert [d["role"] for d in rig.messages.docs] == ["user", "assistant"]
    assert _by_time(rig) == ["user", "assistant"]
    assert stamps[0] < stamps[1]
    assert len(stamps[0]) == len(stamps[1]) == len("2026-01-01T00:00:00.000000+00:00")


@pytest.mark.asyncio
async def test_losing_an_upsert_race_keeps_the_winners_turn(rig):
    write = rig.messages.update_one.side_effect

    async def _lose(query, update, upsert=False):
        doc = update.get("$setOnInsert", {})
        if doc.get("role") == "assistant":
            rig.messages.docs.append({**doc, "content": "The winner"})
            raise DuplicateKeyError("lexi_messages_session_id_uq")
        return await write(query, update, upsert)

    rig.messages.update_one.side_effect = _lose
    _, done = await _collect(rig, await _claim(rig))

    assert done["lexi_response"] == "The winner"
    assert "persistence_degraded" not in done["metadata"]
    await _assert_one_turn(rig, "The winner")


async def _delete_chat(rig):
    """The order of the delete route: session document, messages, then Redis."""
    await rig.sessions.delete_one({"session_id": "s1"})
    await rig.messages.delete_many({"session_id": "s1"})
    await rig.store.delete_session("s1")
    await rig.store.delete_messages("s1")


async def _assert_nothing_left(rig):
    assert rig.sessions.docs == []
    assert rig.messages.docs == []
    assert await rig.store.get_session("s1") is None
    assert await rig.store.get_messages("s1") == []


@pytest.mark.asyncio
async def test_a_chat_deleted_before_the_save_stays_deleted(rig):
    stream = _stream(rig, await _claim(rig))
    await stream.__anext__()  # thinking
    await _delete_chat(rig)
    async for _ in stream:
        pass

    await _assert_nothing_left(rig)


@pytest.mark.asyncio
@pytest.mark.parametrize("during", ["user", "assistant", "count"])
async def test_a_chat_deleted_while_saving_stays_deleted(rig, during):
    collection = rig.sessions if during == "count" else rig.messages
    write = collection.update_one.side_effect

    async def _delete_first(query, update, upsert=False):
        hit = "$push" in update if during == "count" else update.get("$setOnInsert", {}).get("role") == during
        if hit:
            await _delete_chat(rig)
        return await write(query, update, upsert)

    collection.update_one.side_effect = _delete_first
    await _collect(rig, await _claim(rig))

    await _assert_nothing_left(rig)


@pytest.mark.asyncio
async def test_a_chat_known_only_to_redis_is_still_saved(rig):
    rig.sessions.docs.clear()
    await _collect(rig, await _claim(rig))

    await _assert_one_turn(rig)


@pytest.mark.asyncio
async def test_cancelled_chat_keeps_the_key_until_its_save_is_done(rig):
    saving, release = asyncio.Event(), asyncio.Event()
    write = rig.messages.update_one.side_effect

    async def _slow(*args, **kwargs):
        saving.set()
        await release.wait()
        return await write(*args, **kwargs)

    rig.messages.update_one.side_effect = _slow
    claim, saves = await _claim(rig), []
    turn = asyncio.create_task(svc.run_lexi_pipeline(
        request=_request(), session_id="s1", history=[], db=rig.db, quota=_quota(),
        start_time=0.0, claim=claim, saves=saves,
    ))
    await asyncio.wait_for(saving.wait(), 2)
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    await lexi_turn_store.release_claim(claim, saves)  # as the /chat route does in its `finally`
    await _settle()
    with pytest.raises(HTTPException) as busy:
        await _claim(rig)
    assert busy.value.status_code == 409

    release.set()
    await _settle()
    await _claim(rig)
    await _assert_one_turn(rig)


@pytest.mark.asyncio
async def test_chat_feeds_its_corrections_into_the_common_errors_cache(rig, monkeypatch):
    """/lexi/chat writes the same common-errors cache /lexi/stream writes; input_node reads it next turn."""
    async def _process(*args, **kwargs):
        return {
            "tutor_response": "Hello there",
            "metadata": {"models_used": ["groq/m"]},
            "corrections": [
                {"error": "I has", "correction": "I have", "type": "subject_verb_agreement"},
                {"error": "hello", "correction": "Hello", "type": "capitalization"},
            ],
        }

    orch_mod.get_orchestrator.return_value.process.side_effect = _process
    recorded = create_autospec(redis_mod.record_learner_errors)
    monkeypatch.setattr(redis_mod, "record_learner_errors", recorded)

    await _pipeline(rig, await _claim(rig))

    recorded.assert_awaited_once()
    user_id, errors = recorded.await_args.args
    assert user_id == _request().user_id
    assert errors == [{"type": "subject_verb_agreement"}]
