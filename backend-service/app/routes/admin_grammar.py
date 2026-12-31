"""Admin routes: grammar lessons."""

import csv
import io
import logging
from typing import List
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.content import GrammarItem
from app.models.user import User
from app.routes.admin_courses import require_content
from app.schemas.content import (
    GrammarCreate,
    GrammarResponse,
    GrammarUpdate,
)
from app.schemas.response import ApiResponse
from app.services import (
    content_deletion,
    grammar_library,
)
from app.services.admin_import import _bulk_insert_rows, _read_import_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])

@router.get("/grammar", response_model=ApiResponse[List[GrammarResponse]])
async def list_grammar_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(
        select(GrammarItem).order_by(GrammarItem.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} grammar items",
        data=[GrammarResponse.model_validate(item) for item in items]
    )


@router.post("/grammar", response_model=ApiResponse[GrammarResponse])
async def create_grammar_admin(
    payload: GrammarCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    item = GrammarItem(
        title=payload.title,
        level=payload.level,
        topic=payload.topic,
        summary=payload.summary,
        summary_vi=payload.summary_vi,
        content=payload.content,
        examples=payload.examples,
        tags=payload.tags,
        is_active=payload.is_active,
        is_published=payload.is_published,
    )
    grammar_library.ensure_publishable(item)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Grammar created", data=GrammarResponse.model_validate(item))


@router.put("/grammar/{grammar_id}", response_model=ApiResponse[GrammarResponse])
async def update_grammar_admin(
    grammar_id: UUID,
    payload: GrammarUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(GrammarItem).where(GrammarItem.id == grammar_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Grammar item not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)
    grammar_library.ensure_publishable(item)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Grammar updated", data=GrammarResponse.model_validate(item))


@router.delete("/grammar/{grammar_id}", response_model=ApiResponse[dict])
async def delete_grammar_admin(
    grammar_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(GrammarItem).where(GrammarItem.id == grammar_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Grammar item not found")
    await content_deletion.ensure_grammar_deletable(db, grammar_id)
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Grammar deleted", data={"deleted": True, "grammar_id": str(grammar_id)})


@router.post("/grammar/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_grammar(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import grammar rules from CSV or PDF containing CSV-formatted text.

    CSV format: title,level,topic,summary,content,tags
    tags is a ';'-separated list. First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    pending: dict[str, dict] = {}

    for row_num, row in enumerate(reader, start=2):
        title = (row.get("title") or "").strip()
        content_text = (row.get("content") or "").strip()

        if not title or not content_text:
            skipped += 1
            continue

        if title in pending:
            skipped += 1
            continue

        try:
            tags = [t.strip() for t in (row.get("tags") or "").split(";") if t.strip()]
            item = {
                "title": title,
                "level": (row.get("level") or "A1").strip() or "A1",
                "topic": (row.get("topic") or "").strip() or None,
                "summary": (row.get("summary") or "").strip() or None,
                "content": content_text,
                "tags": tags or None,
            }
            item["level"] = GrammarCreate(**item).level
            pending[title] = item
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    existing = set(
        await db.scalars(select(GrammarItem.title).where(GrammarItem.title.in_(pending)))
    ) if pending else set()
    skipped += len(existing)
    created = await _bulk_insert_rows(
        db,
        GrammarItem,
        [value for key, value in pending.items() if key not in existing],
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} grammar rules, skipped {skipped} duplicates/blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )
