"""Fetching openly licensed passages and asking Groq about them.

Shared by the IELTS paper generator and the reading-lesson generator: both read only
passages pinned in a manifest, honour robots.txt, and check what the model says
against the passage itself.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import sys
from datetime import UTC, datetime
from urllib import robotparser
from urllib.parse import urlparse

import httpx

from app.services.ielts_paper_builder import (
    PassageSource,
    extract_gutenberg_paragraphs,
    extract_html_paragraphs,
    normalize_text,
)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT = "LexiLingoContentBot/1.0 (open-licence passage sourcing; +https://github.com/infinityzero3000/lexilingo)"


class PassageRefused(RuntimeError):
    """The source or the model cannot give what was asked, so nothing is written."""


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class GroqChat:
    """JSON-mode chat with a rotating key pool, a call cap and a pause per call."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        keys: list[str],
        model: str,
        concurrency: int = 2,
        delay: float = 6.0,
        reasoning_effort: str = "medium",
    ) -> None:
        self._client = client
        self._keys = itertools.cycle(keys) if keys else None
        self._key_count = len(keys)
        self.model = model
        self._sem = asyncio.Semaphore(max(1, concurrency))
        self._delay = delay
        self._reasoning_effort = reasoning_effort

    async def complete_json(self, *, system: str, user: str, label: str) -> dict:
        if self._keys is None:
            raise SystemExit("Set GROQ_API_KEYS (comma-separated) or GROQ_API_KEY in backend-service/.env")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
            "reasoning_effort": self._reasoning_effort,
            "temperature": 0.6,
            "max_tokens": 8000,
        }
        for attempt in range(max(4, self._key_count)):
            async with self._sem:
                if self._delay:
                    await asyncio.sleep(self._delay)
                headers = {"Authorization": f"Bearer {next(self._keys)}"}
                try:
                    response = await self._client.post(
                        GROQ_URL, json=payload, headers=headers, timeout=180.0
                    )
                except httpx.HTTPError as exc:
                    log(f"    [{label}] network error {type(exc).__name__}; retrying")
                    await asyncio.sleep(3)
                    continue
            status = response.status_code
            if status == 200:
                try:
                    content = response.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(content)
                    if isinstance(parsed, dict):
                        return parsed
                except (KeyError, IndexError, ValueError, TypeError):
                    pass
                log(f"    [{label}] unparseable reply; retrying")
            elif status in (401, 403) or (
                status == 400 and "json_validate_failed" not in response.text
            ):
                raise SystemExit(f"Aborting: Groq rejected the request ({status}): {response.text[:300]}")
            elif status == 429:
                wait = 2 if self._key_count > 1 else 15 * (attempt + 1)
                log(f"    [{label}] rate limited; waiting {wait}s")
                await asyncio.sleep(wait)
            else:
                log(f"    [{label}] HTTP {status}; retrying")
                await asyncio.sleep(5 * (attempt + 1))
        raise PassageRefused(f"{label}: no usable reply from the model after retries")


class RobotsDenied(RuntimeError):
    pass


async def robots_allows(client: httpx.AsyncClient, url: str) -> bool:
    parts = urlparse(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    response = await client.get(robots_url)
    if response.status_code == 404:
        return True
    if response.status_code != 200:
        return False
    parser = robotparser.RobotFileParser()
    parser.parse(response.text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


async def fetch_paragraphs(client: httpx.AsyncClient, source: PassageSource) -> tuple[list[str], str]:
    """The pinned passage as paragraphs, and when it was fetched."""
    url = source.source_url
    if not await robots_allows(client, url):
        raise RobotsDenied(f"robots.txt does not allow fetching {url}")
    response = await client.get(url)
    response.raise_for_status()
    retrieved_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if source.kind == "gutenberg":
        response.encoding = "utf-8"
        return extract_gutenberg_paragraphs(response.text, source.start_marker or ""), retrieved_at
    if source.kind == "wikipedia":
        served = re.search(r'"wgRevisionId":(\d+)', response.text)
        if not served or int(served.group(1)) != source.revision:
            raise PassageRefused(f"{source.id}: Wikipedia did not serve revision {source.revision}")
    return extract_html_paragraphs(response.text), retrieved_at


def evidence_in_passage(evidence: str, passage: str) -> bool:
    haystack = normalize_text(passage)
    fragments = [f for f in re.split(r"\.\.\.|…", evidence) if len(f.split()) >= 3]
    if not fragments:
        return False
    return all(normalize_text(f).strip(" .,;:\"'") in haystack for f in fragments)


def groq_keys() -> list[str]:
    return [
        k.strip()
        for k in (os.getenv("GROQ_API_KEYS") or os.getenv("GROQ_API_KEY") or "").split(",")
        if k.strip()
    ]
