"""Internal KG lookups for backend-service's prerequisite review: read-only, shared-key auth."""
from __future__ import annotations

from fastapi import APIRouter, Query, Security
from pydantic import BaseModel

from api.core.auth import verify_internal_admin_key
from api.services.kg_service_v3 import get_kg_service
from api.services.trace_cag.concept_cards import card_concepts

router = APIRouter(prefix="/api/v1/internal/kg", dependencies=[Security(verify_internal_admin_key)])

MAX_IDS = 200


class ConceptOut(BaseModel):
    id: str
    title: str
    level: str


class EdgeOut(BaseModel):
    prerequisite_id: str
    dependent_id: str


@router.get("/concepts", response_model=list[ConceptOut])
async def search_concepts(
    q: str = Query(default="", max_length=100),
    ids: str = Query(default="", max_length=20_000),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[ConceptOut]:
    concepts = get_kg_service().get_concepts()
    wanted = list(dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()))[:MAX_IDS]
    if wanted:
        return [
            ConceptOut(id=cid, title=concepts[cid].get("title") or "", level=concepts[cid].get("level") or "")
            for cid in wanted
            if cid in concepts
        ]
    needle = q.strip().lower()
    found: list[ConceptOut] = []
    for cid, meta in sorted(concepts.items()):
        title = meta.get("title") or ""
        if needle and needle not in cid.lower() and needle not in title.lower() and needle not in (meta.get("keywords") or "").lower():
            continue
        found.append(ConceptOut(id=cid, title=title, level=meta.get("level") or ""))
        if len(found) >= limit:
            break
    return found


@router.get("/file-prerequisites", response_model=list[EdgeOut])
async def file_prerequisites() -> list[EdgeOut]:
    return [
        EdgeOut(prerequisite_id=source, dependent_id=dependent)
        for dependent, sources in sorted(get_kg_service().get_file_prerequisites().items())
        for source in sources
    ]


@router.get("/card-concepts", response_model=list[str])
async def card_concept_ids() -> list[str]:
    return sorted(card_concepts())
