"""
TraceCAG Edge Functions

Conditional routing logic for the StateGraph.
Determines which node to execute next based on current state.
"""

from typing import Literal
from api.services.trace_cag.state import TraceCAGState


def route_after_diagnosis(state: TraceCAGState) -> Literal["retrieve_node", "ask_clarify_node", "vietnamese_node"]:
    """
    Route after diagnosis based on confidence and learner level.
    
    Decision tree:
    - confidence < 0.5 → ask_clarify (need more info)
    - user explicitly requested native-language explanation → vietnamese_node (any level)
    - level in A1/A2 and errors → vietnamese_node (explain in native language first)
    - otherwise → retrieve (continue normal flow)
    """
    if state.get("diagnosis_policy") == "llm":
        # Role-play (topic chat): the persona always answers. Corrections and
        # their native-language explanation travel in the diagnosis itself, and
        # a confidence of 0 means "ungraded", not "ask the learner what they meant".
        return "retrieve_node"

    confidence = state.get("diagnosis_confidence", 1.0)
    level = state.get("learner_profile", {}).get("level", "B1")
    errors = state.get("diagnosis_errors", [])

    # Very low confidence - need clarification
    if confidence < 0.5:
        return "ask_clarify_node"

    # Explicit native-language request (any level) or beginner with errors
    native_requested = state.get("native_explanation_requested", False)
    if native_requested or (level in ["A1", "A2"] and len(errors) > 0):
        return "vietnamese_node"

    # Normal flow
    return "retrieve_node"


def check_cache_hit(state: TraceCAGState) -> Literal["cache_hit", "process"]:
    """
    RAPID cache gate (paper Alg. 1).

    Both 'reuse' and 'patch' decisions are considered cache hits —
    the ternary decision was already resolved inside cache_gate_node.
    """
    decision = state.get("cache_decision", "full")
    if decision in ("reuse", "patch"):
        return "cache_hit"
    return "process"
