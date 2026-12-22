"""Services package initialization."""

try:
    from api.services.metrics import ExecutionMetrics, get_metrics
except ImportError:
    ExecutionMetrics = None  # type: ignore
    get_metrics = None  # type: ignore

# TraceCAG pipeline (requires langgraph)
try:
    from api.services.trace_cag import TraceCAGPipeline, get_trace_cag
except ImportError:
    TraceCAGPipeline = None  # type: ignore
    get_trace_cag = None  # type: ignore

__all__ = [
    "ExecutionMetrics",
    "get_metrics",
    "TraceCAGPipeline",
    "get_trace_cag",
]
