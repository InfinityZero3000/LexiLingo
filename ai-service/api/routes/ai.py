"""
AI interaction routes

TraceCAG analysis, monitoring and health endpoints
"""

import logging
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field

from api.core.database import get_database
from api.models.schemas import MAX_CHAT_MESSAGE_CHARS
from api.services.trace_cag import get_trace_cag
from api.services.learner_card import backend_profile
from api.routes.admin import verify_admin_api_key
from api.core.groq_key_pool import get_configured_key_count, get_groq_key_pool
from api.services.ai_monitoring import chat_report, llm_key_report, spool_report

logger = logging.getLogger(__name__)
router = APIRouter()


# ============================================================
# REQUEST/RESPONSE SCHEMAS
# ============================================================

class AnalyzeRequest(BaseModel):
    """Request for AI analysis via Orchestrator."""
    text: str = Field(..., max_length=MAX_CHAT_MESSAGE_CHARS, description="User input text to analyze")
    user_id: Optional[str] = Field(None, description="User ID for tracking")
    session_id: str = Field(..., description="Conversation session ID")
    input_type: str = Field("text", description="Input type: 'text' or 'voice'")
    learner_profile: Optional[Dict[str, Any]] = Field(
        None, description="Ignored unless use_supplied_profile; the profile comes from the backend learner card"
    )
    use_supplied_profile: bool = Field(
        False, description="Test only: run on learner_profile with no user id, history, cache or turn metrics"
    )


# ============================================================
# TRACECAG ENDPOINTS (LangGraph-based)
# ============================================================

@router.post(
    "/trace-cag/analyze",
    summary="Analyze input with TraceCAG Pipeline",
    description="""
    LangGraph-based AI analysis with Knowledge Graph integration.
    
    **Architecture:**
    - LangGraph StateGraph orchestration
    - KuzuDB Knowledge Graph for concept expansion
    - Conditional routing based on confidence
    - Streaming support
    
    **Pipeline Nodes:**
    INPUT → KG_EXPAND → DIAGNOSE → RETRIEVE → GENERATE → TTS
    
    **Performance:**
    - Target latency: <350ms
    - KG concept expansion: <5ms
    """
)
async def analyze_with_trace_cag(
    request: AnalyzeRequest,
    _key: str = Depends(verify_admin_api_key),
):
    """Admin-key only: no client calls it, and a learner token here would reach
    the chat pipeline without the Free-tier cap (`enforce_llm_quota`).

    The profile is the backend learner card for `user_id`. A supplied profile is used only with
    `use_supplied_profile`, and then the turn runs with no user id, no session history, no cache
    and no turn metrics, so a made-up profile never touches a real learner's data or the RQ metrics.
    """
    try:
        pipeline = await get_trace_cag()
        if request.use_supplied_profile:
            return await pipeline.analyze(
                user_input=request.text,
                session_id=request.session_id,
                user_id=None,
                input_type=request.input_type,
                learner_profile=dict(request.learner_profile or {}) or None,
                conversation_history=[],
                cache_policy="off",
                defer_turn_metrics=True,
            )
        return await pipeline.analyze(
            user_input=request.text,
            session_id=request.session_id,
            user_id=request.user_id,
            input_type=request.input_type,
            learner_profile=await backend_profile(request.user_id),
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"TraceCAG analysis failed: {str(e)}"
        )


@router.get(
    "/trace-cag/health",
    summary="Health check for TraceCAG",
    description="Check if TraceCAG pipeline is healthy and ready"
)
async def trace_cag_health():
    """Health check endpoint for TraceCAG."""
    try:
        await get_trace_cag()  # raises if the pipeline cannot initialize

        return {
            "status": "healthy",
            "pipeline": "TraceCAG",
            "nodes": [
                "input_node", "kg_expand_node", "diagnose_node",
                "retrieve_node", "generate_node"
            ],
            "backend": "LangGraph StateGraph",
        }
        
    except Exception as e:
        logger.warning("TraceCAG health check failed: %s", e)
        raise HTTPException(status_code=503, detail="TraceCAG unhealthy")


@router.post(
    "/warmup",
    summary="Trigger AI model warmup",
    description="Warm up chat/STT/TTS models in the background.",
)
@router.get(
    "/warmup",
    summary="Trigger AI model warmup",
    description="Warm up chat/STT/TTS models in the background.",
)
async def warmup_models(background_tasks: BackgroundTasks, _key: str = Depends(verify_admin_api_key)):
    """Admin key only, like /warmup: startup already warms the models."""

    async def _do_warmup() -> None:
        try:
            from api.services.model_gateway import get_model_gateway

            gateway = get_model_gateway()
            await gateway.preload_models()
        except Exception:
            # Warmup failures are non-fatal and should not break user requests.
            return

    background_tasks.add_task(_do_warmup)
    return {"status": "warming_up", "message": "Model preload started in background"}


# ============================================================
# MONITORING & TELEMETRY ENDPOINTS (NEW)
# ===========================================================

async def _redis_or_none() -> Any:
    try:
        from api.core.redis_client import RedisClient

        return await RedisClient.get_instance()
    except Exception:
        return None


@router.get(
    "/monitoring/chat",
    summary="Lexi chat turn metrics over a time window",
)
async def get_chat_monitoring(
    _key: str = Depends(verify_admin_api_key),
    window: Literal["1h", "24h", "7d"] = Query("24h"),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> Dict[str, Any]:
    try:
        return await chat_report(db, await _redis_or_none(), window)
    except Exception as exc:
        logger.error("chat monitoring failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Turn metrics are unavailable")


@router.get(
    "/monitoring/observation-spool",
    summary="Learner observation queue state",
)
async def get_observation_spool_monitoring(
    _key: str = Depends(verify_admin_api_key),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> Dict[str, Any]:
    from api.services.telemetry import get_telemetry

    try:
        return await spool_report(db, dict(get_telemetry().counters))
    except Exception as exc:
        logger.error("observation spool monitoring failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Queue state is unavailable")


@router.get(
    "/monitoring/llm-keys",
    summary="Groq key pool state by key index",
)
async def get_llm_key_monitoring(
    _key: str = Depends(verify_admin_api_key),
) -> Dict[str, Any]:
    try:
        configured = get_configured_key_count()
    except ValueError:
        configured = 0
    try:
        return await llm_key_report(get_groq_key_pool(), configured)
    except Exception as exc:
        logger.error("llm key monitoring failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Key pool state is unavailable")


@router.get(
    "/monitoring/dashboard",
    summary="Performance monitoring dashboard",
    description="Comprehensive performance metrics and system statistics"
)
async def get_monitoring_dashboard(
    _key: str = Depends(verify_admin_api_key),
):
    """
    Get comprehensive monitoring data for dashboard.
    
    Includes:
    - Telemetry metrics (latency, cache hits, errors)
    - System stats (CPU, memory, disk)
    - Resource health checks
    - Orchestrator statistics
    - Performance target status
    """
    try:
        from api.services.telemetry import get_telemetry
        from api.services.performance_monitor import get_performance_monitor
        
        telemetry = get_telemetry()
        perf_monitor = get_performance_monitor()
        await get_trace_cag()  # raises if the pipeline cannot initialize

        return {
            "telemetry": telemetry.get_dashboard_data(),
            "system": perf_monitor.get_system_stats(),
            "health": perf_monitor.check_resource_health(),
            "trace_cag": {"status": "active", "backend": "LangGraph"},
            "performance_checks": telemetry.check_performance_targets(),
            "process": perf_monitor.get_process_stats()
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get monitoring data: {str(e)}"
        )


@router.get(
    "/monitoring/metrics/{metric_name}",
    summary="Get specific metric statistics"
)
async def get_metric_stats(
    metric_name: str,
    _key: str = Depends(verify_admin_api_key),
):
    """Get detailed statistics for a specific metric."""
    try:
        from api.services.telemetry import get_telemetry
        
        telemetry = get_telemetry()
        stats = telemetry.get_statistics(metric_name)
        
        if not stats:
            raise HTTPException(
                status_code=404,
                detail=f"Metric '{metric_name}' not found"
            )
        
        return {
            "metric_name": metric_name,
            "statistics": stats,
            "recent_values": [
                {"value": m.value, "timestamp": m.timestamp.isoformat()}
                for m in telemetry.get_recent_metrics(metric_name, minutes=5)
            ]
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get metric stats: {str(e)}"
        )


@router.get(
    "/monitoring/system",
    summary="System resource statistics"
)
async def get_system_stats(
    _key: str = Depends(verify_admin_api_key),
):
    """Get current system resource usage."""
    try:
        from api.services.performance_monitor import get_performance_monitor
        
        monitor = get_performance_monitor()
        
        return monitor.get_system_stats()
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get system stats: {str(e)}"
        )


@router.get(
    "/monitoring/health",
    summary="System health check"
)
async def check_system_health(
    _key: str = Depends(verify_admin_api_key),
):
    """Check system resource health with warnings."""
    try:
        from api.services.performance_monitor import get_performance_monitor
        
        monitor = get_performance_monitor()
        
        health = monitor.check_resource_health()
        
        # Return 503 if critical warnings exist
        if not health["healthy"] and health["critical_count"] > 0:
            raise HTTPException(
                status_code=503,
                detail="System has critical resource warnings"
            )
        
        return health
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to check health: {str(e)}"
        )
