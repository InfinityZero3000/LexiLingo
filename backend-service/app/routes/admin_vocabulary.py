"""Admin routes: vocabulary cards."""

import csv
import io
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud.vocabulary import USER_WORD_STATUS
from app.models.user import User
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    VocabularyItem,
    discovery_columns,
)
from app.routes.admin_courses import require_content
from app.schemas.response import ApiResponse
from app.services import (
    content_deletion,
)
from app.services.admin_import import _bulk_insert_rows, _read_import_text
from app.services.vocabulary_catalog import publish_user_card
from app.services.vocabulary_import_gate import import_gaps, translation_of
from app.services.vocabulary_provenance import invalidate_edited_provenance
from app.services.vocabulary_translation import (
    LOCALES as IMPORT_LOCALES,
)
from app.services.vocabulary_translation import (
    missing_parts,
    real_definition,
    schedule_enrichment,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])

async def _assert_word_free(
    db: AsyncSession,
    word: str,
    part_of_speech: PartOfSpeech,
    own_id: Optional[UUID] = None,
    definition: Optional[str] = None,
) -> None:
    """409 before the unique indexes turn a duplicate into a 500."""
    same_word = func.lower(VocabularyItem.word) == word.strip().lower()
    query = select(VocabularyItem.id).where(same_word, VocabularyItem.part_of_speech == part_of_speech)
    if own_id:
        query = query.where(VocabularyItem.id != own_id)
    if await db.scalar(query.limit(1)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'"{word}" already exists with this part of speech',
        )
    sense = real_definition(definition).lower()
    if not sense:
        return
    query = select(VocabularyItem.part_of_speech).where(
        same_word, func.lower(func.trim(VocabularyItem.definition)) == sense
    )
    if own_id:
        query = query.where(VocabularyItem.id != own_id)
    if twin := await db.scalar(query.limit(1)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'"{word}" already has this definition as a {twin.value}; edit that card instead',
        )


def _missing(vocab: VocabularyItem) -> list[str]:
    """What the card still lacks; the background translator fills translations."""
    gaps = missing_parts(real_definition(vocab.definition), vocab.translation, vocab.word)
    return gaps if vocab.pronunciation else [*gaps, "pronunciation"]


class VocabularyListResponse(ApiResponse[List[dict]]):
    total: int = 0


@router.get("/vocabulary", response_model=VocabularyListResponse)
async def list_vocabulary(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    search: Optional[str] = Query(None, max_length=100),
    level: Optional[DifficultyLevel] = None,
    part_of_speech: Optional[PartOfSpeech] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
) -> VocabularyListResponse:
    """List vocabulary items, filtered by word/translation text, CEFR level, POS, and creation date, with the filtered total."""
    conditions = []
    if level is not None:
        conditions.append(VocabularyItem.difficulty_level == level)
    if part_of_speech is not None:
        conditions.append(VocabularyItem.part_of_speech == part_of_speech)
    if date_from is not None:
        conditions.append(VocabularyItem.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to is not None:
        conditions.append(
            VocabularyItem.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        )
    term = (search or "").strip()
    if term:
        needle = term.lower()
        conditions.append(
            or_(
                func.lower(VocabularyItem.word).contains(needle, autoescape=True),
                func.lower(VocabularyItem.translation["vi"].as_string()).contains(needle, autoescape=True),
            )
        )
    total = await db.scalar(select(func.count()).select_from(VocabularyItem).where(*conditions)) or 0
    result = await db.execute(
        select(VocabularyItem)
        .where(*conditions)
        .order_by(VocabularyItem.word, VocabularyItem.id)
        .limit(limit)
        .offset(offset)
    )
    items = result.scalars().all()

    return VocabularyListResponse(
        success=True,
        message=f"Retrieved {len(items)} vocabulary items",
        total=total,
        data=[{
            "id": str(item.id),
            "word": item.word,
            "definition": getattr(item, "definition", None),
            "translation": item.translation,
            "part_of_speech": item.part_of_speech,
            "pronunciation": getattr(item, "pronunciation", None),
            "difficulty_level": item.difficulty_level,
            "created_at": item.created_at.isoformat() if getattr(item, "created_at", None) else None,
        } for item in items]
    )


@router.post("/vocabulary", response_model=ApiResponse[dict])
async def create_vocabulary(
    word: str,
    definition: str,
    translation: str = "",
    part_of_speech: PartOfSpeech = PartOfSpeech.NOUN,
    pronunciation: Optional[str] = None,
    difficulty_level: DifficultyLevel = DifficultyLevel.A1,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    """
    Create a new vocabulary item.
    
    Args:
        word: The vocabulary word
        definition: English definition
        translation: Vietnamese translation
        part_of_speech: Part of speech (noun, verb, adjective, etc.)
        pronunciation: IPA pronunciation
        difficulty_level: CEFR level (A1, A2, B1, B2, C1, C2)
    
    Admin only endpoint.
    """
    await _assert_word_free(db, word, part_of_speech, definition=definition)
    vocab = VocabularyItem(
        word=word,
        definition=definition,
        translation={"vi": translation} if translation else {},
        part_of_speech=part_of_speech,
        pronunciation=pronunciation,
        difficulty_level=difficulty_level
    )
    db.add(vocab)
    await db.commit()
    await db.refresh(vocab)
    missing = _missing(vocab)
    if missing:
        await schedule_enrichment(vocab)

    return ApiResponse(
        success=True,
        message="Vocabulary created" + (f"; still missing: {', '.join(missing)}" if missing else ""),
        data={
            "id": str(vocab.id),
            "word": vocab.word,
            "definition": vocab.definition,
            "translation": vocab.translation,
            "missing": missing,
        }
    )


@router.delete("/vocabulary/{vocab_id}", response_model=ApiResponse[dict])
async def delete_vocabulary(
    vocab_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    """
    Delete a vocabulary item.
    
    Admin only endpoint.
    """
    result = await db.execute(
        select(VocabularyItem).where(VocabularyItem.id == vocab_id)
    )
    vocab = result.scalar_one_or_none()
    
    if not vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vocabulary not found"
        )
    
    await content_deletion.ensure_vocabulary_deletable(db, vocab_id)
    await db.delete(vocab)
    await db.commit()
    
    return ApiResponse(
        success=True,
        message="Vocabulary deleted successfully",
        data={"deleted": True, "vocab_id": str(vocab_id)}
    )


@router.put("/vocabulary/{vocab_id}", response_model=ApiResponse[dict])
async def update_vocabulary(
    vocab_id: UUID,
    word: Optional[str] = None,
    definition: Optional[str] = None,
    translation: Optional[str] = None,
    part_of_speech: Optional[PartOfSpeech] = None,
    pronunciation: Optional[str] = None,
    difficulty_level: Optional[DifficultyLevel] = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
):
    """Update a vocabulary item."""
    result = await db.execute(
        select(VocabularyItem).where(VocabularyItem.id == vocab_id)
    )
    vocab = result.scalar_one_or_none()
    if not vocab:
        raise HTTPException(status_code=404, detail="Vocabulary not found")

    if word is not None or part_of_speech is not None or definition is not None:
        await _assert_word_free(
            db, word or vocab.word, part_of_speech or vocab.part_of_speech, vocab_id,
            definition if definition is not None else vocab.definition,
        )
    if word is not None: vocab.word = word
    if definition is not None:
        if definition != vocab.definition and isinstance(vocab.translation, dict):
            # The translated definitions describe the old wording; the
            # translate script refills them.
            vocab.translation = {k: v for k, v in vocab.translation.items() if k != "definitions"}
        vocab.definition = definition
    if translation is not None:
        # Merge: the other locales and examples live in the same dict.
        vocab.translation = {**(vocab.translation or {}), "vi": translation}
    if part_of_speech is not None: vocab.part_of_speech = part_of_speech
    if pronunciation is not None: vocab.pronunciation = pronunciation
    if difficulty_level is not None: vocab.difficulty_level = difficulty_level
    invalidate_edited_provenance(vocab)

    await db.commit()
    await db.refresh(vocab)
    
    return ApiResponse(
        success=True,
        message="Vocabulary updated successfully",
        data={
            "id": str(vocab.id),
            "word": vocab.word,
            "definition": vocab.definition,
            "translation": vocab.translation,
            "part_of_speech": vocab.part_of_speech,
            "difficulty_level": vocab.difficulty_level,
            "missing": _missing(vocab),
        }
    )


@router.post("/vocabulary/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_vocabulary(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import vocabulary from CSV, or a PDF holding CSV text. First row: headers.

    Columns: word, part_of_speech, difficulty_level, pronunciation, definition, example,
    translation (or vi), es, fr, ja, ko, zh, and definition_<locale> for the six locales.
    Only complete rows are imported (vocabulary_import_gate); every other row comes back in
    ``errors`` with what it lacks. A word already filed under that part of speech, or with
    that definition under another one, is skipped as a duplicate; a learner's private card is
    not one: the row takes it over and counts as imported.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors: list[str] = []
    pending: dict[tuple[str, str], dict] = {}
    senses: dict[tuple[str, str], int] = {}

    for row_num, raw in enumerate(reader, start=2):
        cell = lambda name: (raw.get(name) or "").strip()  # noqa: E731
        # Not crud.normalize_word: it strips characters, and the gate must see them to refuse.
        word = " ".join(cell("word").lower().split())
        if not word:
            skipped += 1
            continue
        row = {
            "word": word,
            "pos": cell("part_of_speech").lower(),
            "level": cell("difficulty_level").upper(),
            "pronunciation": cell("pronunciation"),
            "definition": cell("definition"),
            "examples": [cell("example")] if cell("example") else [],
            "vi": cell("vi") or cell("translation"),
            **{loc: cell(loc) for loc in ("es", "fr", "ja", "ko", "zh")},
            "definitions": {loc: cell(f"definition_{loc}") for loc in IMPORT_LOCALES},
        }
        gaps = import_gaps(row)
        if gaps:
            errors.append(f"Row {row_num} ({word}): missing {', '.join(gaps)}")
            continue
        key = (word, row["pos"])
        sense = (word, row["definition"].lower())
        if key in pending or sense in senses:
            skipped += 1
            continue
        senses[sense] = row_num
        pending[key] = {
            "word": word,
            **discovery_columns(word),
            "definition": row["definition"],
            "translation": translation_of(row),
            "part_of_speech": PartOfSpeech(row["pos"]),
            "pronunciation": row["pronunciation"],
            "difficulty_level": DifficultyLevel(row["level"]),
        }

    rows = []
    published = 0
    if pending:
        filed = (
            await db.scalars(
                select(VocabularyItem)
                .where(func.lower(VocabularyItem.word).in_({key[0] for key in pending}))
                .order_by(VocabularyItem.id)
                .with_for_update()
            )
        ).all()
        by_pos = {(c.word.lower(), PartOfSpeech(c.part_of_speech).value): c for c in filed}
        by_sense = {(c.word.lower(), (c.definition or "").strip().lower()): c for c in filed}
        for (word, pos), value in pending.items():
            sense = (word, value["definition"].lower())
            card = by_sense.get(sense) or by_pos.get((word, pos))
            if card is None:
                rows.append(value)
                continue
            if card.content_status != USER_WORD_STATUS:
                skipped += 1
                continue
            # A learner's private card is not a catalogue duplicate: the complete row takes it over.
            by_sense.pop((word, (card.definition or "").strip().lower()), None)
            publish_user_card(
                card,
                definition=value["definition"],
                translation=value["translation"],
                level=value["difficulty_level"],
                pronunciation=value["pronunciation"],
                tags=None,
            )
            if (word, pos) not in by_pos:
                by_pos.pop((word, PartOfSpeech(card.part_of_speech).value), None)
                card.part_of_speech = value["part_of_speech"]
                by_pos[(word, pos)] = card
            by_sense[sense] = card
            await db.flush()
            published += 1
    created = published + await _bulk_insert_rows(
        db,
        VocabularyItem,
        rows,
        conflict_columns=("word", "part_of_speech"),
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=(
            f"Imported {created} words, skipped {skipped} duplicates"
            + (f", {len(errors)} incomplete rows not imported" if errors else "")
        ),
        data={
            "created": created,
            "skipped": skipped,
            "rejected": len(errors),
            "errors": errors[:50],
        }
    )
