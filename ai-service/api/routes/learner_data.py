"""Internal: backend-service asks for a deleted account's data to be removed here too."""

from uuid import UUID

from fastapi import APIRouter, Depends, Security
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field

from api.core.auth import verify_internal_admin_key
from api.core.database import get_database
from api.services import learner_purge

router = APIRouter(
    prefix="/api/v1/internal/learner-data",
    dependencies=[Security(verify_internal_admin_key)],
)


class PurgeRequest(BaseModel):
    user_ids: list[UUID] = Field(min_length=1, max_length=500)


@router.get("/owners")
async def list_owners(db: AsyncIOMotorDatabase = Depends(get_database)) -> dict[str, list[str]]:
    return {"user_ids": await learner_purge.owners(db)}


@router.post("/purge")
async def purge_learners(
    body: PurgeRequest, db: AsyncIOMotorDatabase = Depends(get_database)
) -> dict[str, dict[str, int]]:
    return {"deleted": await learner_purge.purge(db, [str(u) for u in body.user_ids])}
