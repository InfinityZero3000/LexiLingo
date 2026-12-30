"""Report-only view of how much content carries review and generation evidence."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_resource
from app.models.user import User
from app.services import content_evidence

router = APIRouter(prefix="/admin/content-evidence", tags=["Admin"])


@router.get("/summary")
async def content_evidence_summary(
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("courses")),
) -> dict:
    return {"success": True, "data": await content_evidence.evidence_summary(db)}
