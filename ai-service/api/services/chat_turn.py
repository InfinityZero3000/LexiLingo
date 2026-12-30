"""How a chat turn ends, whichever surface it came from: a graphless reply, one refund, one audit status."""

import logging
from typing import Any, Dict, List, Optional

from api.core.quota_guard import LLM_FREE_TIER_KEY, refund_daily_request
from api.services.lexi_turn_store import SAFE_RESPONSE_MODEL

logger = logging.getLogger(__name__)

# The turn an apology refunds is the one enforce_llm_quota charged.
FREE_CHAT_QUOTA_KEY = LLM_FREE_TIER_KEY
BUSY_RETRY_AFTER_SECONDS = 15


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


def finished_with(models_used: Optional[List[str]], default: str) -> str:
    """The one model name a turn is settled under; the pipeline's own apology counts as no answer."""
    models = models_used or [default]
    return SAFE_RESPONSE_MODEL if "safe_tutor_fallback" in models else ", ".join(models)


class ChatTurn:
    """One charged turn. It may fail in several places; it is refunded once."""

    def __init__(self, user_id: str, charged_at: float) -> None:
        self.user_id = user_id
        self.charged_at = charged_at
        self.status = "success"
        self._settled = False

    async def finish(self, model_used: str, *, truncated: bool = False) -> Dict[str, Any]:
        """Settle the turn; returns what the client should be told about how it ended."""
        self.status = audit_status(model_used)
        meta: Dict[str, Any] = {}
        if not self._settled:
            self._settled = True
            meta = await settle_unanswered_turn(self.user_id, model_used, self.charged_at)
        if truncated:
            logger.warning("Chat reply was cut short mid-stream model=%s", model_used)
            meta["truncated"] = True
        return meta

    async def fail(self) -> Dict[str, Any]:
        """The turn ended with an error instead of a reply."""
        return await self.finish(SAFE_RESPONSE_MODEL)


def graphless_state(
    *,
    user_text: str,
    session_id: str,
    user_id: str,
    learner_profile: Dict[str, Any],
    history: List[Dict[str, Any]],
    reason: str,
    input_type: str = "text",
    topic_system_prompt: Optional[str] = None,
    external_context: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """State for a turn whose graph failed: persona, learner and history are known, nothing was graded.

    `degraded_reason` marks it so the caller records no score, evidence or cache entry for it.
    """
    from api.services.trace_cag.state import create_initial_state

    state: Dict[str, Any] = dict(create_initial_state(
        user_input=user_text,
        session_id=session_id,
        user_id=user_id,
        input_type=input_type,
        learner_profile=learner_profile,
        cache_policy="off",
        generation_policy="skip",
        topic_system_prompt=topic_system_prompt,
    ))
    state.update(
        conversation_history=history,
        diagnosis_confidence=0.0,
        path="degraded",
        error=reason,
        degraded_reason=reason,
        diagnosis_graded=False,
    )
    if external_context:
        state["external_context"] = list(external_context)
    return state
