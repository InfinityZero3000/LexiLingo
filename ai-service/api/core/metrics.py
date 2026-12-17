"""Prometheus metrics for ai-service, exposed at /metrics on the internal network."""

from __future__ import annotations

import logging

from fastapi import FastAPI

logger = logging.getLogger(__name__)


def enable_metrics(app: FastAPI) -> bool:
    """Never raises: losing metrics must not cost chat, STT or TRACE-CAG."""
    try:
        import prometheus_fastapi_instrumentator.routing as routing
        from prometheus_fastapi_instrumentator import Instrumentator
        from starlette.routing import Match, Mount

        def safe_route_name(scope, routes, route_name=None):
            for route in routes:
                match, child_scope = route.matches(scope)
                if match == Match.FULL:
                    if not hasattr(route, "path"):
                        if hasattr(route, "routes"):
                            return safe_route_name({**scope, **child_scope}, route.routes, route_name)
                        return route_name
                    route_name = route.path
                    if isinstance(route, Mount) and route.routes:
                        child = safe_route_name({**scope, **child_scope}, route.routes, route_name)
                        route_name = None if child is None else route_name + child
                    return route_name
                if match == Match.PARTIAL and route_name is None and hasattr(route, "path"):
                    route_name = route.path
            return None

        routing._get_route_name = safe_route_name
        Instrumentator(
            should_group_status_codes=True,
            excluded_handlers=["/health", "/metrics"],
        ).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
        return True
    except Exception as exc:
        logger.warning("Prometheus metrics disabled: %s", exc)
        return False
