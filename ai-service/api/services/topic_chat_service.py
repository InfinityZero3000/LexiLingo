"""Topic Chat Service — extracted business logic from send_topic_message route."""

import asyncio
import json
import logging
import re
import time
import unicodedata
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Callable, Coroutine, Iterable

from api.repositories.topic_chat_repository import TopicChatRepository
from api.core.background import spawn
from api.services.chat_turn import ChatTurn, graphless_state
from api.services.lexi_chat_service import HEARTBEAT_INTERVAL_S, STREAM_PERSIST_TIMEOUT_S
from api.services.lexi_turn_store import SAFE_RESPONSE_MODEL
from api.services.subgraph_hot_cache import get_subgraph
from api.services.internal_payloads import strip_jit_graph_blocks
import os


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default

logger = logging.getLogger(__name__)

SAFE_FIXED_RESPONSE = (
    "I'm sorry, I can't respond right now. "
    "Please try again shortly."
)

# The LLM's diagnosis or none: no regex fallback, closed labels (nodes_v2.diagnose_node).
_TOPIC_DIAGNOSIS_POLICY = "llm"

_EXPLAIN_IN_NATIVE = ("A1", "A2", "B1")


async def build_topic_learner_profile(user_id: str | None, story_level: str) -> dict[str, Any]:
    """`level` stays the story's (it sets the persona's difficulty); only the
    language of correction explanations follows the learner: native up to B1,
    English from B2. Without a card it falls back to the story level."""
    from api.services.learner_card import card_level, get_learner_card
    from api.utils.languages import iso_to_language_name

    card = await get_learner_card(user_id) if user_id else None
    level = card_level(card) or str(story_level or "B1").upper()
    native = iso_to_language_name(str((card or {}).get("native_language") or ""))
    return {
        "level": story_level,
        "explanation_language": native if level in _EXPLAIN_IN_NATIVE else "English",
    }


_PRIMARY_TIMEOUT = _env_float("TOPIC_TRACECAG_TIMEOUT_SEC", 12.0)
_RETRY_TIMEOUT = _env_float("TOPIC_TRACECAG_RETRY_TIMEOUT_SEC", 6.0)
# The JSON route sends nothing until the reply is whole, so its last attempt is bounded too.
_GRAPHLESS_TIMEOUT = 20.0


class _ModelUnavailable(RuntimeError):
    """The pipeline ran but no provider answered: asking the same providers again will not help."""


def sanitize_topic_response(text: str) -> str:
    """Best-effort cleanup for malformed JSON tails leaked by model outputs.

    Shared by the JSON route and the SSE stream generator below — moved here
    (was route-local `_sanitize_topic_response`) so both call sites use the
    exact same cleanup instead of drifting apart.
    """
    candidate = strip_jit_graph_blocks(text)
    if not candidate:
        return candidate

    # Common case: normal sentence followed by broken JSON tail like `],"e":[]}`.
    last_sentence_end = max(candidate.rfind("."), candidate.rfind("!"), candidate.rfind("?"))
    if 0 <= last_sentence_end < len(candidate) - 1:
        tail = candidate[last_sentence_end + 1 :].strip()
        has_json_punct = any(ch in tail for ch in "{}[]") and ":" in tail
        long_alpha_tokens = re.findall(r"[A-Za-z]{2,}", tail)
        if tail and has_json_punct and not long_alpha_tokens:
            candidate = candidate[: last_sentence_end + 1].strip()

    return candidate


async def _run_with_heartbeats(
    make_coro: Callable[[], Coroutine[Any, Any, Any]],
    timeout_s: float,
) -> AsyncGenerator[Any, None]:
    """Run `make_coro()` to completion, yielding SSE heartbeat strings while
    it's in flight so the caller can forward them to the client and keep
    proxies from treating the connection as idle. The final yielded item is
    the coroutine's actual result (never a str, since heartbeats are).

    Raises asyncio.TimeoutError if `timeout_s` elapses before completion.
    """
    task = asyncio.ensure_future(make_coro())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while not task.done():
        if loop.time() >= deadline:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            raise asyncio.TimeoutError(f"deadline of {timeout_s}s exceeded")
        remaining = max(0.05, min(HEARTBEAT_INTERVAL_S, deadline - loop.time()))
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=remaining)
        except asyncio.TimeoutError:
            yield "event: heartbeat\ndata: {}\n\n"
    yield await task


async def resolve_kg_seeds(
    session: dict[str, Any],
    redis_client: Any,
) -> list[str]:
    """Load KG seed concepts from session doc, fallback to subgraph cache."""
    kg_seeds: list[str] = list(session.get("kg_seed_concepts") or [])
    if not kg_seeds:
        try:
            subgraph = await get_subgraph(session.get("story_id", ""), redis_client)
            if subgraph:
                kg_seeds = subgraph.get("seed_concepts", [])
        except Exception as exc:
            logger.debug("[topic_chat_service] ignored subgraph fallback error: %s", exc)
    return kg_seeds


@dataclass
class TracecagResult:
    ai_response: str
    llm_metadata: dict[str, Any]
    diagnosis_errors: list[dict[str, Any]] = field(default_factory=list)
    # Full graph state, kept only for persist_trace_observations (concept_ids
    # + diagnosis_errors) — not for display/response building.
    trace_result: dict[str, Any] = field(default_factory=dict)


async def call_tracecag_with_retry(
    message: str,
    session_id: str,
    user_id: str,
    difficulty_level: str,
    conversation_history: list[dict[str, Any]],
    kg_seeds: list[str],
    preferred_llm: str,
    topic_system_prompt: str | None = None,
    external_context: list[dict[str, Any]] | None = None,
    primary_timeout: float = _PRIMARY_TIMEOUT,
    retry_timeout: float = _RETRY_TIMEOUT,
) -> TracecagResult:
    """Primary TraceCAG call -> degraded retry -> reply without the graph -> SAFE_FIXED_RESPONSE."""
    from api.services.orchestrator import get_orchestrator

    learner_profile = await build_topic_learner_profile(user_id, difficulty_level)

    try:
        graph_start = time.time()
        orchestrator = await get_orchestrator()
        graph_result = await asyncio.wait_for(
            orchestrator.process(
                user_input=message,
                session_id=session_id,
                user_id=user_id,
                learner_profile=learner_profile,
                conversation_history=conversation_history[-6:],
                retrieval_policy="rapid",
                diagnosis_policy=_TOPIC_DIAGNOSIS_POLICY,
                generation_policy="auto",
                topic_system_prompt=topic_system_prompt,
                external_context=external_context,
                kg_seed_concepts=kg_seeds or None,
                # ponytail: topic persona changes output; include prompt in cache key before enabling.
                cache_policy="off",
            ),
            timeout=primary_timeout,
        )
        ai_response = str(graph_result.get("tutor_response") or "").strip()
        if not ai_response or graph_result.get("error") or "safe_tutor_fallback" in (graph_result.get("metadata") or {}).get("models_used", []):
            raise RuntimeError("TraceCAG returned empty tutor_response")
        graph_metadata = graph_result.get("metadata", {}) or {}
        llm_metadata = {
            "provider": "trace-cag",
            "model": ", ".join(graph_metadata.get("models_used") or ["trace-cag_pipeline"]),
            "latency_ms": int((time.time() - graph_start) * 1000),
            "fallback_used": preferred_llm != "trace-cag",
        }
        logger.info("Topic chat response via TraceCAG")
        return TracecagResult(
            ai_response=ai_response,
            llm_metadata=llm_metadata,
            diagnosis_errors=list(graph_result.get("diagnosis_errors") or []),
            trace_result=graph_result,
        )

    except Exception as graph_err:
        logger.error("TraceCAG failed for topic chat (primary): %s", graph_err)

    try:
        retry_start = time.time()
        orchestrator = await get_orchestrator()
        retry_result = await asyncio.wait_for(
            orchestrator.process(
                user_input=message,
                session_id=session_id,
                user_id=user_id,
                learner_profile=learner_profile,
                conversation_history=[],
                cache_policy="off",
                retrieval_policy="rapid",
                diagnosis_policy=_TOPIC_DIAGNOSIS_POLICY,
                generation_policy="auto",
                topic_system_prompt=topic_system_prompt,
                external_context=external_context,
            ),
            timeout=retry_timeout,
        )
        ai_response = str(retry_result.get("tutor_response") or "").strip()
        if not ai_response or retry_result.get("error") or "safe_tutor_fallback" in (retry_result.get("metadata") or {}).get("models_used", []):
            raise _ModelUnavailable("TraceCAG degraded retry returned empty tutor_response")
        retry_meta = retry_result.get("metadata", {}) or {}
        llm_metadata = {
            "provider": "trace-cag",
            "model": ", ".join(retry_meta.get("models_used") or ["trace-cag_retry"]),
            "latency_ms": int((time.time() - retry_start) * 1000),
            "fallback_used": True,
            "retry_mode": "trace-cag_degraded",
        }
        return TracecagResult(
            ai_response=ai_response,
            llm_metadata=llm_metadata,
            diagnosis_errors=list(retry_result.get("diagnosis_errors") or []),
            trace_result=retry_result,
        )

    except Exception as retry_err:
        logger.error("TraceCAG failed for topic chat (degraded retry): %s", retry_err)
        reply, provider_info = "", {}
        if not isinstance(retry_err, _ModelUnavailable):
            state = graphless_state(
                user_text=message,
                session_id=session_id,
                user_id=user_id,
                learner_profile=learner_profile,
                history=conversation_history[-6:],
                reason=type(retry_err).__name__,
                topic_system_prompt=topic_system_prompt,
                external_context=external_context,
            )
            try:
                async with asyncio.timeout(_GRAPHLESS_TIMEOUT):
                    reply, provider_info = await _generate_reply(state, message)
            except Exception as gen_err:
                logger.error("Topic chat reply without the graph failed: %s", gen_err)
        return TracecagResult(
            ai_response=reply or SAFE_FIXED_RESPONSE,
            llm_metadata=_streamed_llm_metadata(
                provider_info, {"fallback_used": True, "retry_mode": "graphless"}
            ) if reply else dict(_SAFE_LLM_METADATA),
        )


_SAFE_LLM_METADATA = {
    "provider": SAFE_RESPONSE_MODEL,
    "model": "safe_fixed_response",
    "latency_ms": 0,
    "fallback_used": True,
}


async def _generate_reply(state: dict[str, Any], message: str) -> tuple[str, dict[str, Any]]:
    """The whole reply for a prepared (or graphless) state, and which provider wrote it."""
    from api.services.trace_cag.nodes_v2 import build_generation_prompt, stream_llm_tokens

    provider_info: dict[str, Any] = {}
    system_prompt, llm_messages = build_generation_prompt(state)
    tokens = [
        token
        async for token in stream_llm_tokens(
            system_prompt=system_prompt,
            messages=llm_messages,
            user_input=message,
            provider_info=provider_info,
        )
    ]
    return "".join(tokens).strip(), provider_info


def _streamed_llm_metadata(
    provider_info: dict[str, Any], context_meta: dict[str, Any]
) -> dict[str, Any]:
    metadata = {
        "provider": "trace-cag",
        "model": f"{provider_info.get('provider', 'unknown')}/{provider_info.get('model', 'unknown')}",
        "latency_ms": context_meta.get("context_latency_ms", 0),
        "fallback_used": context_meta.get("fallback_used", False),
    }
    if "retry_mode" in context_meta:
        metadata["retry_mode"] = context_meta["retry_mode"]
    if provider_info.get("truncated"):
        metadata["truncated"] = True
    return metadata


def settled_model(llm_metadata: dict[str, Any]) -> str:
    """The model name a topic turn is refunded and audited under."""
    if llm_metadata.get("provider") == SAFE_RESPONSE_MODEL:
        return SAFE_RESPONSE_MODEL
    return str(llm_metadata.get("model") or "trace-cag")


def _norm_prompt(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(folded.split()).rstrip(" .!?,;:")


def is_scripted_prompt(message: str, story_prompts: Iterable[str] | None) -> bool:
    """True when the learner sent one of the app's own suggested prompts verbatim."""
    target = _norm_prompt(message)
    return bool(target) and any(_norm_prompt(p) == target for p in (story_prompts or []))


async def is_scripted_turn(session: dict[str, Any], message: str, db: Any) -> bool:
    """Check the session's story prompts (stored at start; older sessions fall back to the story)."""
    prompts = session.get("suggested_prompts")
    if prompts is None and session.get("story_id"):
        try:
            from api.services.story_service import StoryService

            story = await StoryService(db).get_story_by_id(session["story_id"])
            prompts = (story.suggested_prompts if story else None) or []
        except Exception as exc:
            logger.warning("Scripted-prompt lookup failed (treated as typed): %s", exc)
            prompts = []
    return is_scripted_prompt(message, prompts)


def turn_was_graded(trace: dict[str, Any] | None) -> bool:
    """False when the diagnosis could not run: such a turn is ungraded, and
    recording it would score it as error-free."""
    if not trace:
        return False
    scores = trace.get("scores") if isinstance(trace.get("scores"), dict) else {}
    confidence = scores.get("diagnosis_confidence", trace.get("diagnosis_confidence", 1.0))
    try:
        return float(confidence) > 0.0
    except (TypeError, ValueError):
        return True


def build_turn_hints(
    response: str,
    diagnosis_errors: list[dict[str, Any]] | None,
    user_text: str,
    scripted: bool,
) -> tuple[str, Any, list[dict[str, Any]]]:
    """Shared by the JSON route and the SSE stream: (clean_text, hints, accepted_errors).

    Corrections come from the diagnosis only, and only when grounded in the
    learner's message. A scripted (app-suggested) message gets none, and
    nothing about it may be recorded as learner evidence.
    """
    from api.services.educational_hints_parser import EducationalHintsParser

    # Strip internal markers before the educational parser can interpret them
    # as hint brackets and leave an unmarked JSON fragment behind.
    clean, hints = EducationalHintsParser.parse(strip_jit_graph_blocks(response))
    if scripted:
        return clean, hints, []
    hints, accepted = EducationalHintsParser.corrections_from_diagnosis(
        hints, diagnosis_errors, user_text
    )
    return clean, hints, accepted


async def persist_topic_turn(
    session_id: str,
    user_id: str,
    message: str,
    ai_response: str,
    repo: TopicChatRepository,
    truncated: bool = False,
) -> str:
    """Insert user + AI messages, update session activity. Returns ai_message_id."""
    now = datetime.now(timezone.utc)

    ai_message_id = str(uuid.uuid4())
    await repo.insert_messages_bulk([
        {
            "message_id": str(uuid.uuid4()),
            "session_id": session_id,
            "user_id": user_id,
            "content": message,
            "role": "user",
            "timestamp": now,
        },
        {
            "message_id": ai_message_id,
            "session_id": session_id,
            "content": ai_response,
            "role": "assistant",
            "timestamp": now,
            **({"truncated": True} if truncated else {}),
        },
    ])
    await repo.update_session_activity(session_id, now, message_count_increment=2)
    return ai_message_id


async def stream_tracecag_topic_message(
    *,
    message: str,
    session_id: str,
    user_id: str,
    difficulty_level: str,
    conversation_history: list[dict[str, Any]],
    kg_seeds: list[str],
    topic_system_prompt: str | None,
    repo: TopicChatRepository,
    quota: Any,
    start_time: float,
    request_id: str,
    scripted: bool = False,
    external_context: list[dict[str, Any]] | None = None,
    primary_timeout: float = _PRIMARY_TIMEOUT,
    retry_timeout: float = _RETRY_TIMEOUT,
) -> AsyncGenerator[str, None]:
    """SSE generator for streaming topic chat.

    Events: thinking / heartbeat / chunk / done / error.

    Mirrors call_tracecag_with_retry's fallbacks (primary -> degraded retry ->
    graphless reply -> SAFE_FIXED_RESPONSE) so the streaming endpoint is no less
    resilient than the JSON one, but calls analyze_for_streaming
    (generation_policy="skip") instead of orchestrator.process() so the full
    KG/diagnosis/retrieval context is still built, and streams the LLM call
    here instead of inside the graph. Provider tokens are buffered and
    sanitized (EducationalHintsParser + sanitize_topic_response) BEFORE any
    text reaches the client — chunks are words of the already-clean
    response, never raw provider deltas, so internal markers can't leak.
    The save starts before the first chunk, so a reply the learner saw is stored
    even when the client leaves.
    """
    from api.core.audit_emitter import emit_ai_audit_event
    from api.services.orchestrator import get_orchestrator

    turn = ChatTurn(user_id, start_time)

    async def _audit(latency_ms: int) -> None:
        await emit_ai_audit_event({
            "request_id": request_id,
            "user_id": user_id,
            "endpoint": "topic.send_message.stream",
            "status": turn.status,
            "session_id": session_id,
            "latency_ms": latency_ms,
            "quota": {
                "rpm_used": quota.rpm_used,
                "rpm_limit": quota.rpm_limit,
                "rpd_used": quota.rpd_used,
                "rpd_limit": quota.rpd_limit,
                "tpm_used": quota.tpm_used,
                "tpm_limit": quota.tpm_limit,
                "tpd_used": quota.tpd_used,
                "tpd_limit": quota.tpd_limit,
            },
        })

    async def _error(text: str) -> str:
        await _audit(int((time.time() - start_time) * 1000))
        return f"event: error\ndata: {json.dumps({'error': text})}\n\n"

    yield "event: thinking\ndata: {}\n\n"

    learner_profile = await build_topic_learner_profile(user_id, difficulty_level)

    orchestrator = None
    try:
        async for item in _run_with_heartbeats(get_orchestrator, primary_timeout):
            if isinstance(item, str):
                yield item
            else:
                orchestrator = item
    except Exception as exc:
        logger.error("Topic /stream orchestrator warm failed: %s", exc)
        await turn.fail()
        yield await _error("Service is starting up. Please try again.")
        return

    def _prep_kwargs(hist: list[dict[str, Any]]) -> dict[str, Any]:
        return dict(
            user_input=message,
            session_id=session_id,
            user_id=user_id,
            learner_profile=learner_profile,
            conversation_history=hist,
            retrieval_policy="rapid",
            diagnosis_policy=_TOPIC_DIAGNOSIS_POLICY,
            topic_system_prompt=topic_system_prompt,
            external_context=external_context,
            cache_policy="off",
        )

    raw_state: dict[str, Any] | None = None
    context_meta: dict[str, Any] = {}

    try:
        prep_start = time.time()
        async for item in _run_with_heartbeats(
            lambda: orchestrator.pipeline.analyze_for_streaming(
                **_prep_kwargs(conversation_history[-6:]),
                kg_seed_concepts=kg_seeds or None,
            ),
            primary_timeout,
        ):
            if isinstance(item, str):
                yield item
            else:
                raw_state = item
        context_meta = {
            "fallback_used": False,
            "context_latency_ms": int((time.time() - prep_start) * 1000),
        }
    except Exception as primary_err:
        logger.error("Topic /stream context prep failed (primary): %s", primary_err)
        raw_state = None

    if raw_state is None:
        try:
            retry_start = time.time()
            async for item in _run_with_heartbeats(
                lambda: orchestrator.pipeline.analyze_for_streaming(
                    **_prep_kwargs([]),
                ),
                retry_timeout,
            ):
                if isinstance(item, str):
                    yield item
                else:
                    raw_state = item
            context_meta = {
                "fallback_used": True,
                "retry_mode": "trace-cag_degraded",
                "context_latency_ms": int((time.time() - retry_start) * 1000),
            }
        except Exception as retry_err:
            logger.error("Topic /stream context prep failed (degraded retry): %s", retry_err)
            raw_state = graphless_state(
                user_text=message,
                session_id=session_id,
                user_id=user_id,
                learner_profile=learner_profile,
                history=conversation_history[-6:],
                reason=type(retry_err).__name__,
                topic_system_prompt=topic_system_prompt,
                external_context=external_context,
            )
            context_meta = {"fallback_used": True, "retry_mode": "graphless"}

    provider_info: dict[str, Any] = {}
    ai_response = ""
    try:
        ai_response, provider_info = await _generate_reply(raw_state, message)
    except Exception as gen_err:
        logger.error("Topic /stream LLM generation error: %s", gen_err)

    truncated = bool(ai_response) and bool(provider_info.get("truncated"))
    if ai_response:
        llm_metadata = _streamed_llm_metadata(provider_info, context_meta)
    else:
        ai_response = SAFE_FIXED_RESPONSE
        llm_metadata = dict(_SAFE_LLM_METADATA)

    clean_response, parsed_hints, accepted_errors = build_turn_hints(
        ai_response,
        raw_state.get("diagnosis_errors"),
        message,
        scripted,
    )
    display_response = sanitize_topic_response(clean_response or ai_response)
    if not display_response:
        await turn.fail()
        yield await _error("No safe response available")
        return
    llm_metadata.update(await turn.finish(settled_model(llm_metadata), truncated=truncated))
    if accepted_errors:
        from api.core.redis_client import record_learner_errors
        await record_learner_errors(user_id, accepted_errors)

    educational_hints_dict = None
    if parsed_hints and parsed_hints.has_hints():
        educational_hints_dict = parsed_hints.to_dict()

    save = spawn(
        asyncio.wait_for(
            persist_topic_turn(
                session_id=session_id,
                user_id=user_id,
                message=message,
                ai_response=display_response,
                repo=repo,
                truncated=truncated,
            ),
            timeout=STREAM_PERSIST_TIMEOUT_S,
        ),
        name="topic_turn_save",
    )

    for word in (display_response.split(" ") if display_response else []):
        yield f"event: chunk\ndata: {json.dumps({'text': word + ' '})}\n\n"

    try:
        ai_message_id = await asyncio.shield(save)
    except Exception:
        # Logged by the save itself. The learner has the text, but this chat will not remember it.
        turn.status = "degraded"
        yield await _error("This reply could not be saved to the chat history.")
        return

    if not scripted and turn_was_graded(raw_state):
        try:
            from api.services.learner_observation_spool import persist_trace_observations

            await persist_trace_observations(
                user_id=user_id,
                session_id=session_id,
                turn_id=ai_message_id,
                trace_result=raw_state,
                # Topic chat is typed only, and TopicChatRequest carries no
                # CEFR level, so the band is left to the backend's default.
                skill="writing",
                learner_text=message,
            )
        except Exception as observation_err:
            logger.error(
                "Topic learner observation durability degraded: %s",
                type(observation_err).__name__,
            )

    processing_time = int((time.time() - start_time) * 1000)

    done_payload = json.dumps({
        "message_id": ai_message_id,
        "session_id": session_id,
        "ai_response": display_response,
        "clean_response": display_response,
        "educational_hints": educational_hints_dict,
        "processing_time_ms": processing_time,
        "llm_metadata": llm_metadata,
    })
    yield f"event: done\ndata: {done_payload}\n\n"

    logger.info(
        "Topic /stream complete — %dms, model: %s",
        processing_time, llm_metadata.get("model"),
    )
    await _audit(processing_time)
