"""Private service-to-service route: the approved prerequisite edges ai-service merges in memory."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.kg_prerequisite import KgPrerequisiteEdge
from app.routes.learner_state import require_learner_state_service
from app.services.kg_prerequisites import approved_version

router = APIRouter(prefix="/internal/kg", tags=["Internal KG"])


@router.get("/prerequisite-edges")
async def approved_prerequisite_edges(
    _caller: str = Depends(require_learner_state_service),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    rows = (
        await db.execute(
            select(KgPrerequisiteEdge.prerequisite_id, KgPrerequisiteEdge.dependent_id)
            .where(KgPrerequisiteEdge.status == "approved")
            .order_by(KgPrerequisiteEdge.prerequisite_id, KgPrerequisiteEdge.dependent_id)
        )
    ).all()
    pairs = [(a, b) for a, b in rows]
    return {
        "version": approved_version(pairs),
        "edges": [{"prerequisite_id": a, "dependent_id": b} for a, b in pairs],
    }
