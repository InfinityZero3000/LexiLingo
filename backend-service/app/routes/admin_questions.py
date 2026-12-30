"""Admin routes: question bank and test exams."""

import csv
import io
import json
import logging
from datetime import datetime, timezone
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import ai_service_client
from app.core.blank_contract import question_bank_problems
from app.core.database import get_db
from app.core.refusal import refusal
from app.models.content import GrammarItem, QuestionItem, TestExam
from app.models.user import User
from app.routes.admin_courses import require_content
from app.schemas.content import (
    QuestionCreate,
    QuestionResponse,
    QuestionUpdate,
    TestExamCreate,
    TestExamResponse,
    TestExamUpdate,
)
from app.schemas.response import ApiResponse
from app.services import (
    content_deletion,
    level_exam_service,
    question_bank_builder,
    question_review,
)
from app.services.admin_audit import record_admin_action
from app.services.admin_import import _bulk_insert_rows, _read_import_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])

async def _require_grammar(db: AsyncSession, grammar_id: Optional[UUID]) -> None:
    if grammar_id is not None and await db.get(GrammarItem, grammar_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grammar item not found")


@router.get("/questions", response_model=ApiResponse[List[QuestionResponse]])
async def list_questions_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    level: Optional[str] = Query(None, max_length=20),
    q: Optional[str] = Query(None, max_length=200),
    question_type: Optional[str] = Query(None, max_length=50),
    review_state: Optional[Literal["needs_review", "approved", "rejected", "human"]] = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    stmt = select(QuestionItem)
    if review_state == "human":
        stmt = stmt.where(QuestionItem.review_state.is_(None))
    elif review_state:
        stmt = stmt.where(QuestionItem.review_state == review_state)
    if level and level.strip():
        stmt = stmt.where(QuestionItem.difficulty_level == level.strip().upper())
    if q and q.strip():
        stmt = stmt.where(QuestionItem.prompt.ilike(f"%{q.strip()}%"))
    if question_type and question_type.strip():
        stmt = stmt.where(QuestionItem.question_type == question_type.strip())
    result = await db.execute(
        stmt.order_by(QuestionItem.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} questions",
        data=[QuestionResponse.model_validate(item) for item in items]
    )


@router.post("/questions", response_model=ApiResponse[QuestionResponse])
async def create_question_admin(
    payload: QuestionCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    await _require_grammar(db, payload.grammar_id)
    item = QuestionItem(
        prompt=payload.prompt,
        question_type=payload.question_type,
        options=payload.options,
        answer=payload.answer,
        explanation=payload.explanation,
        difficulty_level=payload.difficulty_level,
        tags=payload.tags,
        grammar_id=payload.grammar_id,
        is_active=payload.is_active,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Question created", data=QuestionResponse.model_validate(item))


@router.put("/questions/{question_id}", response_model=ApiResponse[QuestionResponse])
async def update_question_admin(
    question_id: UUID,
    payload: QuestionUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(QuestionItem).where(QuestionItem.id == question_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Question not found")

    await _require_grammar(db, payload.grammar_id)
    changes = payload.model_dump(exclude_unset=True)
    problems = question_bank_problems(
        changes.get("prompt", item.prompt),
        changes.get("question_type", item.question_type),
        changes.get("options", item.options),
        changes.get("answer", item.answer),
    )
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid question: " + "; ".join(problems),
        )
    if changes.get("is_active") is True and not question_review.activation_allowed(item, changes):
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "An AI-drafted question can be switched on only after a reviewer approved this exact text",
            {"reason": "needs_review", "review_state": item.review_state},
        )
    for field, value in changes.items():
        setattr(item, field, value)
    withdrawn = question_review.withdraw_if_edited(item)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(
        success=True,
        message="Question updated; its approval was withdrawn" if withdrawn else "Question updated",
        data=QuestionResponse.model_validate(item),
    )


class QuestionReviewRequest(BaseModel):
    decision: Literal["approve", "reject"]
    reason: Optional[str] = Field(None, max_length=1000)
    # The `content_hash` the reviewer was shown; approval is refused if the text changed since.
    expected_hash: Optional[str] = Field(None, max_length=128)


@router.post("/questions/{question_id}/review", response_model=ApiResponse[QuestionResponse])
async def review_question_admin(
    question_id: UUID,
    payload: QuestionReviewRequest,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content),
):
    """Approve or reject an AI-drafted question. Approval re-runs the item rules,
    stamps the hash of the text approved and switches the question on; any later edit
    to that text withdraws it. A human-written question has nothing to review."""
    item = await db.get(QuestionItem, question_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Question not found")
    if not question_review.is_ai(item):
        raise refusal(
            status.HTTP_409_CONFLICT, "Only an AI-drafted question is reviewed", {"reason": "not_ai_drafted"}
        )
    reason = (payload.reason or "").strip()
    warnings: list[str] = []
    if payload.decision == "reject":
        if len(reason) < question_review.REJECT_REASON_MIN_CHARS:
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"A rejection needs a reason of at least {question_review.REJECT_REASON_MIN_CHARS} characters",
                {"reason": "reason_required"},
            )
    else:
        if payload.expected_hash != question_review.question_hash(item):
            raise refusal(
                status.HTTP_409_CONFLICT,
                "The question changed since it was shown; reload it and review again",
                {"reason": "content_changed"},
            )
        if not level_exam_service.is_gradable(item):
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The server cannot grade this question with certainty",
                {"reason": "not_gradable"},
            )
        results = await ai_service_client.content_lint(
            item.difficulty_level, [question_bank_builder.lint_exercise(item)]
        )
        if not results:
            raise refusal(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The item-rules service did not answer; nothing was approved",
                {"reason": "lint_unavailable"},
            )
        if results[0]["blocking"]:
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The item rules block this question: " + "; ".join(results[0]["blocking"]),
                {"reason": "lint_blocking", "blocking": results[0]["blocking"]},
            )
        warnings = list(results[0]["warnings"])

    question_review.apply_review(
        item,
        decision=payload.decision,
        reviewer_id=str(admin_user.id),
        reason=reason or None,
        now=datetime.now(timezone.utc),
        warnings=warnings,
    )
    record_admin_action(
        db,
        admin_user,
        f"question_{payload.decision}",
        "question_bank",
        question_id,
        {"decision": payload.decision, "reason": reason or None, "hash": question_review.question_hash(item)},
        request,
    )
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Question approved" if payload.decision == "approve" else "Question rejected", data=QuestionResponse.model_validate(item))


@router.delete("/questions/{question_id}", response_model=ApiResponse[dict])
async def delete_question_admin(
    question_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(QuestionItem).where(QuestionItem.id == question_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Question not found")
    await content_deletion.ensure_question_deletable(db, question_id)
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Question deleted", data={"deleted": True, "question_id": str(question_id)})


@router.post("/questions/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_questions(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import questions from CSV or PDF containing CSV-formatted text.

    CSV format: prompt,question_type,difficulty_level,options,answer,explanation,tags
    options/answer are JSON (quote the cell, e.g. "[""A"",""B""]"). tags is ';'-separated.
    First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    rows: list[dict] = []
    seen_rows: set[str] = set()

    for row_num, row in enumerate(reader, start=2):
        prompt = (row.get("prompt") or "").strip()
        if not prompt:
            skipped += 1
            continue

        try:
            options_raw = (row.get("options") or "").strip()
            answer_raw = (row.get("answer") or "").strip()
            tags = [t.strip() for t in (row.get("tags") or "").split(";") if t.strip()]
            parsed_row = {
                "prompt": prompt,
                "question_type": (row.get("question_type") or "mcq").strip() or "mcq",
                "difficulty_level": (row.get("difficulty_level") or "A1").strip() or "A1",
                "options": json.loads(options_raw) if options_raw else None,
                "answer": json.loads(answer_raw) if answer_raw else None,
                "explanation": (row.get("explanation") or "").strip() or None,
                "tags": tags or None,
            }
            parsed_row["difficulty_level"] = QuestionCreate(**parsed_row).difficulty_level
            signature = json.dumps(parsed_row, sort_keys=True)
            if signature in seen_rows:
                skipped += 1
                continue
            seen_rows.add(signature)
            rows.append(parsed_row)
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    # A file can carry anything, model output included, so an imported question goes
    # through the same review gate as an AI draft before the level exam may draw it.
    imported_at = datetime.now(timezone.utc).isoformat()
    for parsed_row in rows:
        parsed_row.update(
            is_active=False,
            review_state=question_review.NEEDS_REVIEW,
            provenance={"origin": "csv_import", "imported_by": str(admin_user.id),
                        "imported_at": imported_at, "source_file": file.filename},
        )
    created = await _bulk_insert_rows(db, QuestionItem, rows)
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} questions for review, skipped {skipped} blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )


@router.get("/test-exams", response_model=ApiResponse[List[TestExamResponse]])
async def list_test_exams_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(
        select(TestExam).order_by(TestExam.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} test exams",
        data=[TestExamResponse.model_validate(item) for item in items]
    )


@router.post("/test-exams", response_model=ApiResponse[TestExamResponse])
async def create_test_exam_admin(
    payload: TestExamCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    item = TestExam(
        title=payload.title,
        description=payload.description,
        level=payload.level,
        duration_minutes=payload.duration_minutes,
        passing_score=payload.passing_score,
        question_ids=[str(q) for q in payload.question_ids] if payload.question_ids else None,
        is_published=payload.is_published,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Test exam created", data=TestExamResponse.model_validate(item))


@router.put("/test-exams/{test_exam_id}", response_model=ApiResponse[TestExamResponse])
async def update_test_exam_admin(
    test_exam_id: UUID,
    payload: TestExamUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(TestExam).where(TestExam.id == test_exam_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Test exam not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "question_ids" in update_data and update_data["question_ids"] is not None:
        update_data["question_ids"] = [str(q) for q in update_data["question_ids"]]
    for field, value in update_data.items():
        setattr(item, field, value)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Test exam updated", data=TestExamResponse.model_validate(item))


@router.delete("/test-exams/{test_exam_id}", response_model=ApiResponse[dict])
async def delete_test_exam_admin(
    test_exam_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(TestExam).where(TestExam.id == test_exam_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Test exam not found")
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Test exam deleted", data={"deleted": True, "test_exam_id": str(test_exam_id)})


@router.post("/test-exams/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_test_exams(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import test exams from CSV or PDF containing CSV-formatted text.

    CSV format: title,description,level,duration_minutes,passing_score,question_ids,is_published
    question_ids is a ';'-separated list of question UUIDs. First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    pending: dict[str, dict] = {}

    for row_num, row in enumerate(reader, start=2):
        title = (row.get("title") or "").strip()
        if not title:
            skipped += 1
            continue

        if title in pending:
            skipped += 1
            continue

        try:
            question_ids = [q.strip() for q in (row.get("question_ids") or "").split(";") if q.strip()]
            published_raw = (row.get("is_published") or "").strip().lower()
            item = {
                "title": title,
                "description": (row.get("description") or "").strip() or None,
                "level": (row.get("level") or "A1").strip() or "A1",
                "duration_minutes": int(row.get("duration_minutes") or 20),
                "passing_score": int(row.get("passing_score") or 70),
                "question_ids": question_ids or None,
                "is_published": published_raw in ("true", "1", "yes", "có"),
            }
            item["level"] = TestExamCreate(**item).level
            pending[title] = item
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    existing = set(
        await db.scalars(select(TestExam.title).where(TestExam.title.in_(pending)))
    ) if pending else set()
    skipped += len(existing)
    created = await _bulk_insert_rows(
        db,
        TestExam,
        [value for key, value in pending.items() if key not in existing],
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} test exams, skipped {skipped} duplicates/blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )
