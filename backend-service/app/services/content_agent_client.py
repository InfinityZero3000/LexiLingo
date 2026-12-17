"""Authenticated client for the AI service content-agent API."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from app.core.config import settings


class ContentAgentClient:
    def __init__(self) -> None:
        if not settings.CONTENT_AGENT_SERVICE_TOKEN.strip():
            raise RuntimeError("CONTENT_AGENT_SERVICE_TOKEN is not configured")
        self._base_url = settings.AI_SERVICE_URL.rstrip("/")
        self._headers = {
            "X-Content-Agent-Token": settings.CONTENT_AGENT_SERVICE_TOKEN
        }
        self._timeout = httpx.Timeout(settings.CONTENT_AGENT_AI_TIMEOUT_SECONDS)

    async def ingest_records(
        self, job_id: uuid.UUID, records: list[dict[str, Any]]
    ) -> dict[str, Any]:
        # Only uploads are ingested directly (datasets arrive as pinned snapshots), and
        # ai-service refuses a batch not named "admin_upload": without it every upload
        # job failed at 15% with a bare 422.
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/internal/content-agent/jobs/{job_id}/records",
                headers=self._headers,
                json={"source_name": "admin_upload", "records": records},
            )
        response.raise_for_status()
        return response.json()

    async def generate(
        self, job_id: uuid.UUID, config: dict[str, Any]
    ) -> dict[str, Any]:
        generation_fields = {
            "levels",
            "sources",
            "title_focus",
            "topic_focus",
            "word_list",
            "units_per_course",
            "lessons_per_unit",
            "words_per_lesson",
            "exercises_per_lesson",
            "exercise_mix",
            "confidence_threshold",
        }
        generation_config = {
            key: value for key, value in config.items() if key in generation_fields
        }
        timeout = httpx.Timeout(settings.CONTENT_AGENT_GENERATE_TIMEOUT_SECONDS)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{self._base_url}/internal/content-agent/jobs/{job_id}/generate",
                headers=self._headers,
                json=generation_config,
            )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"]
        return payload

    async def suggest_words(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Right after a deploy the embedding model may still be loading.
        timeout = httpx.Timeout(settings.CONTENT_AGENT_GENERATE_TIMEOUT_SECONDS)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{self._base_url}/internal/content-agent/suggest-words",
                headers=self._headers,
                json=payload,
            )
        response.raise_for_status()
        return response.json()

    async def attach_snapshots(
        self,
        job_id: uuid.UUID,
        snapshots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        references = [
            {
                "source_id": snapshot["source_id"],
                "source_version": snapshot["source_version"],
                "snapshot_id": snapshot["snapshot_id"],
            }
            for snapshot in snapshots
        ]
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/internal/content-agent/jobs/{job_id}/snapshots",
                headers=self._headers,
                json={"snapshots": references},
            )
        response.raise_for_status()
        return response.json()

    async def list_sources(self) -> list[dict[str, Any]]:
        """Return the approved source catalog from the AI service."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(
                f"{self._base_url}/internal/content-agent/sources",
                headers=self._headers,
            )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict):
            return payload.get("data", payload.get("sources", []))
        if isinstance(payload, list):
            return payload
        return []

    async def delete_context(self, job_id: uuid.UUID) -> None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.delete(
                f"{self._base_url}/internal/content-agent/jobs/{job_id}",
                headers=self._headers,
            )
        if response.status_code != 404:
            response.raise_for_status()
