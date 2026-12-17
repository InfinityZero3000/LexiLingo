"""Pull admin-approved prerequisite_of edges from backend-service into the KG's in-memory overlay.

Never touches Kuzu or the content version: card keys and the subgraph cache depend on both.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from api.core.config import settings
from api.services.kg_service_v3 import get_kg_service

logger = logging.getLogger(__name__)

FETCH_TIMEOUT_SECONDS = 10.0


def _parse_edges(body: Any) -> tuple[str, list[tuple[str, str]]] | None:
    if not isinstance(body, dict) or not isinstance(body.get("version"), str) or not isinstance(body.get("edges"), list):
        return None
    edges: list[tuple[str, str]] = []
    for item in body["edges"]:
        if not isinstance(item, dict):
            return None
        prerequisite, dependent = item.get("prerequisite_id"), item.get("dependent_id")
        if not isinstance(prerequisite, str) or not isinstance(dependent, str) or prerequisite == dependent:
            return None
        edges.append((prerequisite, dependent))
    return body["version"], edges


async def refresh_approved_prerequisites(client: httpx.AsyncClient | None = None) -> bool:
    """True when the overlay now matches backend-service; on any error the old overlay stays."""
    token = settings.LEARNER_STATE_INTERNAL_TOKEN
    if not token:
        return False
    owned = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(FETCH_TIMEOUT_SECONDS))
    try:
        response = await http.get(
            f"{settings.LEARNER_STATE_API_URL.rstrip('/')}/kg/prerequisite-edges",
            headers={
                "X-LexiLingo-Service-Token": token,
                "X-LexiLingo-Audience": settings.LEARNER_STATE_INTERNAL_AUDIENCE,
            },
        )
        response.raise_for_status()
        parsed = _parse_edges(response.json())
        if parsed is None:
            logger.warning("[KG] approved prerequisites: malformed response, keeping the previous set")
            return False
        version, edges = parsed
        kg = get_kg_service()
        if version != kg.get_approved_prerequisites_version():
            kg.set_approved_prerequisites(edges, version)
            logger.info("[KG] approved prerequisites updated: %d edge(s), version %s", len(edges), version)
        return True
    except Exception as exc:
        logger.warning("[KG] approved prerequisites refresh failed, keeping the previous set: %s", exc)
        return False
    finally:
        if owned:
            await http.aclose()


async def run_approved_prerequisites_loop(interval_seconds: int) -> None:
    while True:
        await refresh_approved_prerequisites()
        await asyncio.sleep(interval_seconds)
