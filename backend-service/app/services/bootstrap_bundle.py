"""One request that returns what Home and Profile otherwise fetch with ~9 separate GETs."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.request_facts import forget_shared_facts

logger = logging.getLogger(__name__)

Handler = Callable[[AsyncSession], Awaitable[Any]]


@dataclass(frozen=True)
class Section:
    """`path` is the exact request the client would otherwise send; the client seeds its read from it."""

    key: str
    path: str
    handler: Handler


def render_body(result: Any) -> Any:
    body = getattr(result, "body", None)
    if isinstance(body, (bytes, bytearray)):
        return json.loads(body)
    return jsonable_encoder(result)


async def _recover(db: AsyncSession, shared: tuple[Any, ...]) -> None:
    """Clear a failed section's transaction. The rollback expires `shared`, which later sections read."""
    await db.rollback()
    forget_shared_facts(db)
    for instance in shared:
        await db.refresh(instance)


async def run_sections(
    db: AsyncSession, sections: list[Section], *, shared: tuple[Any, ...] = ()
) -> dict[str, dict[str, Any]]:
    """Run sequentially on one session; a failing section is reported, never fatal to the others."""
    out: dict[str, dict[str, Any]] = {}
    for section in sections:
        try:
            out[section.key] = {
                "path": section.path,
                "status": 200,
                "body": render_body(await section.handler(db)),
            }
        except HTTPException as exc:
            await _recover(db, shared)
            out[section.key] = {"path": section.path, "status": exc.status_code, "body": None}
        except Exception:
            logger.exception("bootstrap section %s failed", section.key)
            await _recover(db, shared)
            out[section.key] = {"path": section.path, "status": 500, "body": None}
    return out
