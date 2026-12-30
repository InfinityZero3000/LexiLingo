"""Admin CRUD for IELTS mock tests, with a publish gate that checks the paper
is actually sittable.

Nothing validates paper shape on write elsewhere, and the failure mode is the
expensive one: a missing answer key is only discovered by a learner who has
already spent an hour on the paper. `validate_test_content` is therefore run
before publish, not after.
"""

from __future__ import annotations

import logging
import uuid as uuid_lib
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import content_deletion
from app.core.content_hash import digest
from app.core.database import get_db
from app.core.db_locks import lock_row
from app.core.dependencies import require_resource
from app.core.content_licenses import find_passage_entry, passage_license_problem
from app.core.refusal import refusal
from app.models.ielts import IeltsAttempt, IeltsTest
from app.models.user import User
from app.schemas.response import ApiResponse
from app.services.ielts_service import (
    iter_productive_parts,
    iter_questions,
    iter_sections,
)
from app.services.media_storage import save_media

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/ielts", tags=["Admin IELTS"])

_SKILLS = ("listening", "reading", "writing", "speaking")


class IeltsTestPayload(BaseModel):
    title: str
    description: Optional[str] = None
    test_type: str = "academic"
    skill_scope: str = "full"
    target_band: Optional[str] = None
    slug: Optional[str] = None
    content: Optional[dict] = None
    provenance: Optional[dict] = None
    is_published: Optional[bool] = None


class IeltsTestUpdate(IeltsTestPayload):
    # `content_hash` of the paper the editor opened; without it nothing is compared.
    expected_content_hash: Optional[str] = Field(default=None, max_length=64)


class IeltsTestDetail(BaseModel):
    id: str
    title: str
    description: Optional[str] = None
    test_type: str
    skill_scope: str
    target_band: Optional[str] = None
    slug: Optional[str] = None
    content: Optional[dict] = None
    provenance: Optional[dict] = None
    is_published: bool
    question_count: int = 0
    attempt_count: int = 0
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    content_hash: str


# What the editor saves as a whole, so what a stale save would overwrite.
# Publishing is a separate switch and does not make an open editor stale.
_HASHED_FIELDS = (
    "title", "description", "test_type", "skill_scope", "target_band", "slug", "content", "provenance",
)


def paper_hash(test: IeltsTest) -> str:
    return digest({field: getattr(test, field) for field in _HASHED_FIELDS})


_FULL_SECTION_QUESTIONS = 40
_MIN_BAND_QUESTIONS = 10


def validate_test_content(content: dict | None, skill_scope: str = "full") -> list[str]:
    """Blocking problems that would make the paper unsittable or ungradable."""
    problems: list[str] = []
    sections = list(iter_sections(content))
    if not sections:
        problems.append("Test has no sections")
        return problems

    present = {(s.get("skill") or "").strip().lower() for s in sections}
    if skill_scope == "full":
        missing = [s for s in _SKILLS if s not in present]
        if missing:
            problems.append(
                f"A full test needs all four skills; missing: {', '.join(missing)}"
            )
    elif skill_scope not in present:
        problems.append(f"skill_scope is '{skill_scope}' but no such section exists")

    for skill in ("listening", "reading"):
        questions = list(iter_questions(content, skill))
        if skill in present and not questions:
            problems.append(f"{skill.title()} section has no questions")
        elif skill in present:
            # The band tables are defined on 40 questions and a shorter paper is
            # scaled up to that equivalent, so 5/5 would report band 9. A paper
            # that claims to be a full IELTS test has to carry the real length;
            # a practice set may be shorter but not so short that scaling
            # invents a band.
            floor = (
                _FULL_SECTION_QUESTIONS if skill_scope == "full"
                else _MIN_BAND_QUESTIONS
            )
            if len(questions) < floor:
                problems.append(
                    f"{skill.title()} section has {len(questions)} questions; "
                    f"at least {floor} are needed for the band to mean anything"
                )
        for question in questions:
            key = question.get("key")
            if not key:
                problems.append(f"A {skill} question has no 'key'")
                continue
            accepted = question.get("accepted_answers") or question.get("correct_answer")
            if not accepted:
                problems.append(f"{skill.title()} question '{key}' has no answer key")

    keys = [str(q.get("key")) for q in iter_questions(content) if q.get("key")]
    duplicates = {k for k in keys if keys.count(k) > 1}
    if duplicates:
        problems.append(f"Duplicate question keys: {', '.join(sorted(duplicates))}")

    for skill, part in iter_productive_parts(content):
        part_key = part.get("part_key")
        if not part.get("prompt") and not part.get("cue_card"):
            problems.append(f"{skill.title()} part '{part_key}' has no prompt")

    for section in sections:
        if (section.get("skill") or "").lower() == "listening":
            for part in section.get("parts") or []:
                if isinstance(part, dict) and not part.get("audio_url"):
                    problems.append(
                        f"Listening part {part.get('order') or '?'} has no audio_url"
                    )
    return problems


def provenance_problems(content: dict | None, provenance: dict | None) -> list[str]:
    """One line per reading passage whose licence cannot be shown."""
    entries = []
    if isinstance(provenance, dict) and isinstance(provenance.get("passages"), list):
        entries = [e for e in provenance["passages"] if isinstance(e, dict)]
    problems: list[str] = []
    for section in (content or {}).get("sections") or []:
        if not isinstance(section, dict) or (section.get("skill") or "").lower() != "reading":
            continue
        for index, part in enumerate(section.get("parts") or [], start=1):
            if not isinstance(part, dict):
                continue
            order = part.get("order") or index
            title = part.get("passage_title") or part.get("title")
            entry = find_passage_entry(entries, order, title)
            problem = passage_license_problem(entry)
            if problem:
                label = f"'{title}'" if title else f"{order}"
                problems.append(f"Reading passage {label} {problem}")
    return problems


_GATED_FIELDS = frozenset({"content", "skill_scope", "provenance"})


def _ensure_publishable(content: dict | None, skill_scope: str, provenance: dict | None) -> None:
    licence_problems = provenance_problems(content, provenance)
    if licence_problems:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Test cannot be published: " + "; ".join(licence_problems),
        )
    problems = validate_test_content(content, skill_scope)
    if problems:
        raise refusal(
            status.HTTP_400_BAD_REQUEST,
            "Test cannot be published: " + "; ".join(problems),
            {"reason": "ielts_test_not_publishable", "problems": problems},
        )


def _detail(test: IeltsTest, attempt_count: int = 0) -> IeltsTestDetail:
    return IeltsTestDetail(
        id=str(test.id),
        title=test.title,
        description=test.description,
        test_type=test.test_type,
        skill_scope=test.skill_scope,
        target_band=test.target_band,
        slug=test.slug,
        content=test.content,
        provenance=test.provenance,
        is_published=test.is_published,
        question_count=len(list(iter_questions(test.content))),
        attempt_count=attempt_count,
        created_at=test.created_at.isoformat() if test.created_at else None,
        updated_at=test.updated_at.isoformat() if test.updated_at else None,
        content_hash=paper_hash(test),
    )


@router.get("/tests", response_model=ApiResponse[list[IeltsTestDetail]])
async def admin_list_tests(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    result = await db.execute(
        select(IeltsTest).order_by(IeltsTest.created_at.desc()).limit(limit).offset(offset)
    )
    tests = result.scalars().all()
    counts = dict(
        (
            await db.execute(
                select(IeltsAttempt.test_id, func.count(IeltsAttempt.id)).group_by(
                    IeltsAttempt.test_id
                )
            )
        ).all()
    )
    return ApiResponse(data=[_detail(t, counts.get(t.id, 0)) for t in tests])


@router.get("/tests/{test_id}", response_model=ApiResponse[IeltsTestDetail])
async def admin_get_test(
    test_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    test = await db.get(IeltsTest, test_id)
    if not test:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test not found")
    return ApiResponse(data=_detail(test))


@router.post("/tests", response_model=ApiResponse[IeltsTestDetail])
async def admin_create_test(
    payload: IeltsTestPayload,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    test = IeltsTest(
        title=payload.title,
        description=payload.description,
        test_type=payload.test_type,
        skill_scope=payload.skill_scope,
        target_band=payload.target_band,
        slug=payload.slug,
        content=payload.content or {"sections": []},
        is_published=False,
        created_by=admin_user.id,
    )
    db.add(test)
    await db.commit()
    await db.refresh(test)
    return ApiResponse(message="Created", data=_detail(test))


@router.put("/tests/{test_id}", response_model=ApiResponse[IeltsTestDetail])
async def admin_update_test(
    test_id: UUID,
    payload: IeltsTestUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    test = await lock_row(db, IeltsTest, test_id, key_share=True)
    if not test:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test not found")
    if payload.expected_content_hash and payload.expected_content_hash != paper_hash(test):
        raise refusal(
            status.HTTP_409_CONFLICT,
            "This paper was changed by someone else since you opened it. Reload it before saving.",
            {"reason": "ielts_test_changed"},
        )

    sent = {field: getattr(payload, field) for field in _HASHED_FIELDS}
    changes = {
        field: value for field, value in sent.items()
        if value is not None and value != getattr(test, field)
    }
    publish = test.is_published if payload.is_published is None else payload.is_published
    # A published paper is always sittable and licensed: checked when it goes live and
    # whenever what the checks read changes. A draft may be half-written.
    if publish and (not test.is_published or changes.keys() & _GATED_FIELDS):
        _ensure_publishable(
            changes.get("content", test.content),
            changes.get("skill_scope", test.skill_scope),
            changes.get("provenance", test.provenance),
        )
    for field, value in changes.items():
        setattr(test, field, value)
    test.is_published = publish

    await db.commit()
    await db.refresh(test)
    return ApiResponse(message="Updated", data=_detail(test))


@router.post("/tests/{test_id}/validate", response_model=ApiResponse[dict])
async def admin_validate_test(
    test_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    test = await db.get(IeltsTest, test_id)
    if not test:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test not found")
    problems = validate_test_content(test.content, test.skill_scope)
    problems += provenance_problems(test.content, test.provenance)
    counts = {
        skill: len(list(iter_questions(test.content, skill)))
        for skill in ("listening", "reading")
    }
    counts["productive_parts"] = len(list(iter_productive_parts(test.content)))
    return ApiResponse(
        data={"publishable": not problems, "problems": problems, "counts": counts}
    )


@router.delete("/tests/{test_id}", response_model=ApiResponse[dict])
async def admin_delete_test(
    test_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    test = await db.get(IeltsTest, test_id)
    if not test:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test not found")
    await content_deletion.ensure_ielts_test_deletable(db, test_id)
    await db.delete(test)
    await db.commit()
    return ApiResponse(message="Deleted", data={"id": str(test_id)})


@router.get("/attempts", response_model=ApiResponse[list[dict]])
async def admin_list_attempts(
    test_id: Optional[UUID] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_resource("ielts")),
):
    query = select(IeltsAttempt).order_by(IeltsAttempt.started_at.desc()).limit(limit)
    if test_id:
        query = query.where(IeltsAttempt.test_id == test_id)
    result = await db.execute(query)
    return ApiResponse(
        data=[
            {
                "attempt_id": str(a.id),
                "user_id": str(a.user_id),
                "test_id": str(a.test_id),
                "status": a.status,
                "overall_band": float(a.overall_band) if a.overall_band is not None else None,
                "started_at": a.started_at.isoformat() if a.started_at else None,
                "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            }
            for a in result.scalars().all()
        ]
    )


_AUDIO_TYPES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/aac",
    "audio/x-aac",
    "audio/ogg",
    "audio/webm",
}
_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".webm"}
_MAX_AUDIO_BYTES = 20 * 1024 * 1024
# Multipart framing on top of the file. The app-wide body cap (10 MB) and the
# gateway's both defer to this for the upload route; gateway allows 21m.
MAX_AUDIO_REQUEST_BYTES = _MAX_AUDIO_BYTES + 1024 * 1024


@router.post("/upload-audio", response_model=ApiResponse[dict])
async def admin_upload_listening_audio(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_resource("ielts")),
):
    """Store a Listening recording and return the URL to put in `audio_url`.

    A full Listening section is four recordings and IELTS plays each once, so
    this is the one asset an IELTS paper cannot be authored without.
    """
    extension = Path(file.filename or "audio.mp3").suffix.lower()
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    is_generic_binary = content_type in ("", "application/octet-stream")
    if content_type not in _AUDIO_TYPES and not (is_generic_binary and extension in _AUDIO_EXTENSIONS):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid audio type: {file.content_type}. Allowed: {', '.join(sorted(_AUDIO_TYPES))}",
        )
    contents = await file.read()
    if len(contents) > _MAX_AUDIO_BYTES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Audio too large. Maximum 20MB allowed."
        )

    if extension not in _AUDIO_EXTENSIONS:
        extension = ".mp3"
    url = await save_media("ielts", f"{uuid_lib.uuid4().hex}{extension}", contents)

    return ApiResponse(
        message="Audio uploaded",
        data={"url": url, "size_bytes": len(contents)},
    )
