"""Reading an admin's import file and writing its rows."""

import io
from pathlib import Path

import anyio
from fastapi import HTTPException, UploadFile
from pypdf import PdfReader
from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

_MAX_IMPORT_BYTES = 10 * 1024 * 1024


_MAX_PDF_PAGES = 500


_MAX_PDF_TEXT_CHARS = 2_000_000


def _extract_pdf_text(content: bytes) -> str:
    pages = PdfReader(io.BytesIO(content)).pages
    if len(pages) > _MAX_PDF_PAGES:
        raise HTTPException(status_code=413, detail=f"PDF exceeds the {_MAX_PDF_PAGES}-page limit.")
    extracted: list[str] = []
    total_chars = 0
    for page in pages:
        text = page.extract_text() or ""
        total_chars += len(text)
        if total_chars > _MAX_PDF_TEXT_CHARS:
            raise HTTPException(status_code=413, detail="Extracted PDF text is too large.")
        extracted.append(text)
    return "\n".join(extracted)


async def _read_import_text(file: UploadFile, *, pdf_only: bool = False) -> str:
    suffix = Path(file.filename or "").suffix.lower()
    allowed = (".pdf",) if pdf_only else (".csv", ".pdf")
    if suffix not in allowed:
        detail = "Only PDF files are supported" if pdf_only else "Only CSV and PDF files are supported"
        raise HTTPException(status_code=400, detail=detail)

    content = await file.read(_MAX_IMPORT_BYTES + 1)
    if len(content) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="File too large. Maximum 10MB allowed.")
    if suffix == ".pdf":
        try:
            return await anyio.to_thread.run_sync(_extract_pdf_text, content)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid PDF file") from exc
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV file must be UTF-8 encoded") from exc


async def _bulk_insert_rows(
    db: AsyncSession,
    model,
    rows: list[dict],
    *,
    conflict_columns: tuple[str, ...] = (),
) -> int:
    if not rows:
        return 0
    dialect = db.bind.dialect.name if db.bind else "postgresql"
    if conflict_columns and dialect == "postgresql":
        statement = pg_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        )
    elif conflict_columns and dialect == "sqlite":
        statement = sqlite_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        )
    else:
        statement = insert(model).values(rows)
    result = await db.execute(statement)
    return result.rowcount if result.rowcount is not None and result.rowcount >= 0 else len(rows)
