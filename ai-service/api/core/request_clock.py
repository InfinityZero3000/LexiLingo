"""Stamps when a request reached the app, so a handler can tell how long it waited before running."""

from __future__ import annotations

import time
from typing import Any, Mapping, Optional


class RequestClockMiddleware:
    """Pure ASGI, registered outermost: body parsing, auth and every other middleware come after it."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            scope.setdefault("state", {})["received_at"] = time.time()
        await self.app(scope, receive, send)


def pre_handler_ms(scope: Mapping[str, Any], handler_started_at: float) -> Optional[int]:
    received_at = (scope.get("state") or {}).get("received_at")
    if not isinstance(received_at, (int, float)):
        return None
    return max(0, int((handler_started_at - received_at) * 1000))
