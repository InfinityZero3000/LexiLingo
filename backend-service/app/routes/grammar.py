"""Grammar library for learners."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.content import GrammarLesson, GrammarLessonCard, GrammarLessonList
from app.schemas.response import ApiResponse
from app.services import grammar_library

router = APIRouter(prefix="/grammar", tags=["Grammar"])


@router.get("", response_model=ApiResponse[GrammarLessonList])
async def list_grammar(
    level: str | None = Query(None, pattern="^(A1|A2|B1|B2|C1|C2)$"),
    q: str = Query("", max_length=100),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Published lessons, one page at a time, with the levels that have any."""
    lessons, total = await grammar_library.list_lessons(db, level=level, query=q, limit=limit, offset=offset)
    return ApiResponse(
        success=True,
        message="Grammar lessons retrieved",
        data=GrammarLessonList(
            items=[GrammarLessonCard.model_validate(lesson) for lesson in lessons],
            total=total,
            levels=await grammar_library.levels_with_lessons(db),
        ),
    )


@router.get("/{lesson_id}", response_model=ApiResponse[GrammarLesson])
async def get_grammar_lesson(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    lesson = await grammar_library.read_lesson(db, lesson_id)
    return ApiResponse(success=True, message="Grammar lesson retrieved", data=GrammarLesson.model_validate(lesson))
