"""Prometheus metrics for ai-service, exposed at /metrics on the internal network."""

from __future__ import annotations

import logging

from fastapi import FastAPI

logger = logging.getLogger(__name__)


def enable_metrics(app: FastAPI) -> bool:
    """Never raises: losing metrics must not cost chat, STT or TRACE-CAG."""
    try:
        from prometheus_fastapi_instrumentator import Instrumentator

        Instrumentator(
            should_group_status_codes=True,
            excluded_handlers=["/health", "/metrics"],
        ).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
        return True
    except Exception as exc:
        logger.warning("Prometheus metrics disabled: %s", exc)
        return False
