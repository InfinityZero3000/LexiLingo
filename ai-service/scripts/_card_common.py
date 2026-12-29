"""Shared by build_concept_cards.py and eval_concept_cards.py: Kuzu copy, token budget, Groq calls with real usage."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

SYNCED_SUFFIX = "_synced_files.json"
DEFAULT_KUZU_DB = "data/kuzu_runtime.db"


class BudgetExhausted(RuntimeError):
    """Stop cleanly: the token ceiling, a daily quota 429, or a provider that keeps answering nothing."""


class TokenBudget:
    def __init__(self, limit: int = 0) -> None:
        self.limit = max(0, int(limit))
        self.used = 0
        self.calls = 0

    def add(self, tokens: int) -> None:
        self.used += max(0, int(tokens))
        self.calls += 1

    def check(self) -> None:
        if self.limit and self.used >= self.limit:
            raise BudgetExhausted(f"token ceiling reached ({self.used} >= {self.limit})")


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def prepare_kuzu_copy(source: str | None = None, dest_root: str | None = None) -> tuple[str, str]:
    """Copy the live Kuzu DB, its .wal and the synced-files fingerprint to a temp dir and point KUZU_DB_PATH at it.

    The running service holds the Kuzu lock, so a second process can only read a copy. The KG content version is
    sha256 of `<db_path>_synced_files.json` (`KnowledgeGraphServiceV3._compute_kg_content_version`), so that file is
    copied under the same suffix to make the copy report the service's `kg_version`.
    """
    from api.core.config import settings

    src = Path(source or getattr(settings, "KUZU_DB_PATH", "") or DEFAULT_KUZU_DB).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Kuzu database not found: {src}")
    tmp = tempfile.mkdtemp(prefix="kuzu-copy-", dir=dest_root)
    dst = Path(tmp) / src.name
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)
        wal = Path(str(src) + ".wal")
        if wal.exists():
            shutil.copy2(wal, str(dst) + ".wal")
    synced = Path(str(src) + SYNCED_SUFFIX)
    if synced.exists():
        shutil.copy2(synced, str(dst) + SYNCED_SUFFIX)
    os.environ["KUZU_DB_PATH"] = str(dst)
    settings.KUZU_DB_PATH = str(dst)
    return tmp, str(dst)


def resolve_concepts(arg: str) -> list[str]:
    if arg.strip().lower() == "closed":
        from api.services.trace_cag.concept_cards import card_concepts

        return sorted(card_concepts())
    return [c.strip() for c in arg.split(",") if c.strip()]


def parse_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    match = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class GroqClient:
    """One Groq completion at a time, counting the usage the API reports against a TokenBudget."""

    def __init__(self, budget: TokenBudget, max_consecutive_failures: int = 3) -> None:
        self.budget = budget
        self._max_failures = max_consecutive_failures
        self._failures = 0
        self.last_usage: dict[str, int] = {}

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        json_mode: bool = False,
        reasoning: str = "none",
        temperature: float = 0.3,
        timeout: float = 90.0,
        seed: int | None = None,
    ) -> str | None:
        from api.core.groq_endpoint import groq_chat_url
        from api.core.groq_key_pool import get_available_groq_key, record_groq_key_usage, resolve_groq_model
        from api.services.trace_cag.llm_client import (
            _is_daily_limit,
            _throttled_post_json,
            estimate_chat_tokens,
            groq_key_used,
        )

        self.budget.check()
        model = resolve_groq_model()
        estimate = estimate_chat_tokens(messages, max_tokens)
        key = await get_available_groq_key(estimated_tokens=estimate)
        if not key:
            return self._failed("no Groq key available")
        payload: dict[str, Any] = {
            "model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
            "reasoning_effort": reasoning,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if seed is not None:
            payload["seed"] = seed
        response = await _throttled_post_json(
            provider="groq",
            url=groq_chat_url(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            payload=payload,
            timeout=timeout,
        )
        if response is None:
            return self._failed("provider unavailable")
        if response.status_code == 429 and _is_daily_limit(str(getattr(response, "text", "") or "")):
            raise BudgetExhausted("Groq daily quota exhausted")
        if response.status_code != 200:
            body = str(getattr(response, "text", "") or "")[:300]
            # Provider error bodies may echo request details or credentials.
            print(f"  groq HTTP {response.status_code}", flush=True)
            if response.status_code == 400 and "json_validate_failed" in body:
                return None  # the model broke JSON mode: a content failure the repair loop handles, not a provider fault
            return self._failed(f"HTTP {response.status_code}")
        data = response.json()
        usage = data.get("usage") or {}
        used = int(usage.get("total_tokens") or estimate)
        self.last_usage = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }
        self.budget.add(used)
        await record_groq_key_usage(groq_key_used(response, key), used)
        self._failures = 0
        return str(data["choices"][0]["message"]["content"] or "").strip() or None

    def _failed(self, why: str) -> None:
        self._failures += 1
        if self._failures >= self._max_failures:
            raise BudgetExhausted(f"{self._failures} consecutive failures ({why})")
        return None
