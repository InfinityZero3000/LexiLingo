"""Admin review of prerequisite_of edges: propose, approve, reject, retire.

Approved edges stay in Postgres; ai-service pulls them from /internal/kg/prerequisite-edges and merges
them in memory, so the KG files, Kuzu and the content version never move.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import ai_service_client
from app.core.database import get_db
from app.core.dependencies import require_permission, require_resource
from app.core.refusal import refusal
from app.models.kg_prerequisite import KG_EDGE_STATUSES, KgPrerequisiteEdge
from app.models.user import User
from app.services.kg_prerequisites import (
    MIN_RATIONALE_CHARS,
    MIN_REJECT_NOTE_CHARS,
    Pair,
    find_cycle,
)

router = APIRouter(prefix="/admin/kg/prerequisites", tags=["Admin"])
reviewer = require_permission("knowledge_graph:update")

UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT


class ProposeBody(BaseModel):
    prerequisite_id: str
    dependent_id: str
    rationale: str = ""


class ReviewBody(BaseModel):
    review_note: str | None = None


def _ok(data: Any) -> dict:
    return {"success": True, "data": data}


def _reason(code: int, reason: str, message: str, **details: Any):
    return refusal(code, message, {"reason": reason, **details})


def _unavailable():
    return _reason(status.HTTP_503_SERVICE_UNAVAILABLE, "kg_unavailable", "Knowledge graph service is unavailable")


async def _file_pairs() -> set[Pair]:
    rows = await ai_service_client.kg_file_prerequisites()
    if rows is None:
        raise _unavailable()
    return {(r["prerequisite_id"], r["dependent_id"]) for r in rows}


async def _concept_map(ids: list[str]) -> dict[str, dict[str, str]] | None:
    unique = list(dict.fromkeys(ids))
    if not unique:
        return {}
    found = await ai_service_client.kg_concepts(ids=unique[:200])
    return None if found is None else {c["id"]: c for c in found}


async def _approved_pairs(db: AsyncSession, exclude: uuid.UUID | None = None) -> set[Pair]:
    query = select(KgPrerequisiteEdge.prerequisite_id, KgPrerequisiteEdge.dependent_id).where(
        KgPrerequisiteEdge.status == "approved"
    )
    if exclude is not None:
        query = query.where(KgPrerequisiteEdge.id != exclude)
    return {(a, b) for a, b in (await db.execute(query)).all()}


async def _validate_edge(db: AsyncSession, prerequisite: str, dependent: str, exclude: uuid.UUID | None = None) -> None:
    """Unknown concept, duplicate and cycle checks against the file graph plus the approved set."""
    concepts = await _concept_map([prerequisite, dependent])
    if concepts is None:
        raise _unavailable()
    missing = [c for c in (prerequisite, dependent) if c not in concepts]
    if missing:
        raise _reason(UNPROCESSABLE, "unknown_concept", "Concept not found in the knowledge graph", concepts=missing)
    file_pairs = await _file_pairs()
    approved = await _approved_pairs(db, exclude)
    if (prerequisite, dependent) in file_pairs or (prerequisite, dependent) in approved:
        raise _reason(
            UNPROCESSABLE, "duplicate", "This prerequisite already exists",
            source="file" if (prerequisite, dependent) in file_pairs else "approved",
        )
    cycle = find_cycle(file_pairs | approved, (prerequisite, dependent))
    if cycle:
        raise _reason(UNPROCESSABLE, "cycle", "This edge would create a prerequisite cycle", path=cycle)


def _name(user: User | None) -> str | None:
    return None if user is None else (user.display_name or user.username)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _edge_out(
    edge: KgPrerequisiteEdge,
    concepts: dict[str, dict[str, str]],
    names: dict[uuid.UUID, str | None],
) -> dict:
    pre, dep = concepts.get(edge.prerequisite_id, {}), concepts.get(edge.dependent_id, {})
    return {
        "id": str(edge.id),
        "prerequisite_id": edge.prerequisite_id,
        "dependent_id": edge.dependent_id,
        "prerequisite_title": pre.get("title"),
        "dependent_title": dep.get("title"),
        "prerequisite_level": pre.get("level"),
        "dependent_level": dep.get("level"),
        "status": edge.status,
        "rationale": edge.rationale,
        "proposed_by_name": names.get(edge.proposed_by) if edge.proposed_by else None,
        "reviewed_by_name": names.get(edge.reviewed_by) if edge.reviewed_by else None,
        "reviewed_at": _iso(edge.reviewed_at),
        "review_note": edge.review_note,
        "created_at": _iso(edge.created_at),
    }


async def _serialize(db: AsyncSession, edges: list[KgPrerequisiteEdge]) -> list[dict]:
    ids = [i for e in edges for i in (e.prerequisite_id, e.dependent_id)]
    concepts = await _concept_map(ids) or {}
    user_ids = {u for e in edges for u in (e.proposed_by, e.reviewed_by) if u}
    names: dict[uuid.UUID, str | None] = {}
    if user_ids:
        users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        names = {u.id: _name(u) for u in users}
    return [_edge_out(e, concepts, names) for e in edges]


async def _get_edge(db: AsyncSession, edge_id: uuid.UUID) -> KgPrerequisiteEdge:
    edge = await db.get(KgPrerequisiteEdge, edge_id)
    if edge is None:
        raise refusal(status.HTTP_404_NOT_FOUND, "Edge not found", {"reason": "not_found"})
    return edge


def _check_transition(edge: KgPrerequisiteEdge, allowed: tuple[str, ...], action: str) -> None:
    if edge.status not in allowed:
        raise _reason(
            status.HTTP_409_CONFLICT, "invalid_transition",
            f"Cannot {action} an edge that is {edge.status}", current_status=edge.status,
        )


def _stamp(edge: KgPrerequisiteEdge, new_status: str, admin: User, note: str | None) -> None:
    edge.status = new_status
    edge.reviewed_by = admin.id
    edge.reviewed_at = datetime.now(timezone.utc)
    edge.review_note = (note or "").strip() or None


@router.get("")
async def list_edges(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("knowledge_graph")),
) -> dict:
    if status_filter is not None and status_filter not in KG_EDGE_STATUSES:
        raise _reason(UNPROCESSABLE, "invalid_status", "Unknown status", allowed=list(KG_EDGE_STATUSES))
    counts = {s: 0 for s in KG_EDGE_STATUSES}
    for s, n in (await db.execute(select(KgPrerequisiteEdge.status, func.count()).group_by(KgPrerequisiteEdge.status))).all():
        counts[s] = n
    query = select(KgPrerequisiteEdge)
    if status_filter:
        query = query.where(KgPrerequisiteEdge.status == status_filter)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(KgPrerequisiteEdge.prerequisite_id).like(like),
                func.lower(KgPrerequisiteEdge.dependent_id).like(like),
                func.lower(KgPrerequisiteEdge.rationale).like(like),
            )
        )
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (
        await db.execute(
            query.order_by(KgPrerequisiteEdge.created_at.desc(), KgPrerequisiteEdge.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return _ok({"items": await _serialize(db, list(rows)), "total": total, "counts": counts})


@router.get("/file-edges")
async def file_edges(admin_user: User = Depends(require_resource("knowledge_graph"))) -> dict:
    pairs = sorted(await _file_pairs())
    concepts = await _concept_map([i for p in pairs for i in p]) or {}
    items = []
    for pre, dep in pairs:
        p, d = concepts.get(pre, {}), concepts.get(dep, {})
        items.append({
            "id": f"file:{pre}>{dep}", "prerequisite_id": pre, "dependent_id": dep,
            "prerequisite_title": p.get("title"), "dependent_title": d.get("title"),
            "prerequisite_level": p.get("level"), "dependent_level": d.get("level"),
            "status": "file", "rationale": None, "proposed_by_name": None, "reviewed_by_name": None,
            "reviewed_at": None, "review_note": None, "created_at": None,
        })
    return _ok({"items": items, "total": len(items)})


@router.get("/concepts")
async def search_concepts(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_resource("knowledge_graph")),
) -> dict:
    found = await ai_service_client.kg_concepts(q=q or None, limit=limit)
    if found is None:
        raise _unavailable()
    return _ok(found)


@router.get("/coverage")
async def coverage(
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("knowledge_graph")),
) -> dict:
    card_ids = await ai_service_client.kg_card_concepts()
    if card_ids is None:
        raise _unavailable()
    file_pairs = await _file_pairs()
    approved = await _approved_pairs(db)
    concepts = await _concept_map(card_ids) or {}
    return _ok([
        {
            "id": cid,
            "title": concepts.get(cid, {}).get("title"),
            "prerequisites_file": sum(1 for _, d in file_pairs if d == cid),
            "prerequisites_approved": sum(1 for _, d in approved if d == cid),
        }
        for cid in sorted(card_ids)
    ])


@router.post("", status_code=status.HTTP_201_CREATED)
async def propose_edge(
    body: ProposeBody,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("knowledge_graph")),
) -> dict:
    prerequisite, dependent = body.prerequisite_id.strip(), body.dependent_id.strip()
    rationale = body.rationale.strip()
    if not prerequisite or not dependent or prerequisite == dependent:
        raise _reason(UNPROCESSABLE, "self_loop", "A concept cannot be its own prerequisite")
    if len(rationale) < MIN_RATIONALE_CHARS:
        raise _reason(
            UNPROCESSABLE, "rationale_too_short",
            f"Explain why in at least {MIN_RATIONALE_CHARS} characters", min_length=MIN_RATIONALE_CHARS,
        )
    existing = (
        await db.execute(
            select(KgPrerequisiteEdge).where(
                KgPrerequisiteEdge.prerequisite_id == prerequisite, KgPrerequisiteEdge.dependent_id == dependent
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status in ("proposed", "approved"):
        raise _reason(UNPROCESSABLE, "duplicate", "This prerequisite is already proposed or approved", source=existing.status)
    await _validate_edge(db, prerequisite, dependent)
    if existing is None:
        edge = KgPrerequisiteEdge(
            prerequisite_id=prerequisite, dependent_id=dependent, rationale=rationale,
            status="proposed", proposed_by=admin_user.id,
        )
        db.add(edge)
    else:
        edge = existing
        edge.status, edge.rationale, edge.proposed_by = "proposed", rationale, admin_user.id
        edge.reviewed_by = edge.reviewed_at = edge.review_note = None
    try:
        await db.commit()
    except IntegrityError:
        # Two admins proposed the same pair at once; the unique constraint kept one row.
        await db.rollback()
        raise _reason(UNPROCESSABLE, "duplicate", "This prerequisite is already proposed or approved", source="proposed")
    await db.refresh(edge)
    return _ok((await _serialize(db, [edge]))[0])


@router.post("/{edge_id}/approve")
async def approve_edge(
    edge_id: uuid.UUID,
    body: ReviewBody | None = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(reviewer),
) -> dict:
    edge = await _get_edge(db, edge_id)
    _check_transition(edge, ("proposed",), "approve")
    await _validate_edge(db, edge.prerequisite_id, edge.dependent_id, exclude=edge.id)
    _stamp(edge, "approved", admin_user, body.review_note if body else None)
    await db.commit()
    await db.refresh(edge)
    return _ok((await _serialize(db, [edge]))[0])


@router.post("/{edge_id}/reject")
async def reject_edge(
    edge_id: uuid.UUID,
    body: ReviewBody,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(reviewer),
) -> dict:
    edge = await _get_edge(db, edge_id)
    _check_transition(edge, ("proposed",), "reject")
    return await _close(db, edge, "rejected", admin_user, body.review_note)


@router.post("/{edge_id}/retire")
async def retire_edge(
    edge_id: uuid.UUID,
    body: ReviewBody,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(reviewer),
) -> dict:
    edge = await _get_edge(db, edge_id)
    _check_transition(edge, ("approved",), "retire")
    return await _close(db, edge, "retired", admin_user, body.review_note)


async def _close(db: AsyncSession, edge: KgPrerequisiteEdge, new_status: str, admin: User, note: str | None) -> dict:
    if len((note or "").strip()) < MIN_REJECT_NOTE_CHARS:
        raise _reason(
            UNPROCESSABLE, "note_too_short",
            f"A note of at least {MIN_REJECT_NOTE_CHARS} characters is required", min_length=MIN_REJECT_NOTE_CHARS,
        )
    _stamp(edge, new_status, admin, note)
    await db.commit()
    await db.refresh(edge)
    return _ok((await _serialize(db, [edge]))[0])
