import copy
import json
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Table, and_, func, literal_column, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.content_hash import SERVER_KEYS
from app.core.db_types import GUID, GUIDArray, PortableJSON
from app.models.course import (
    Course,
    CoursePublishRecord,
    Lesson,
    Unit,
    count_exercises,
    sync_exercise_types,
)
from app.models.course_category import CourseCategory
from app.services import content_evidence

FILE_FORMAT = 1
TABLES: dict[str, Table] = {
    "course_categories": CourseCategory.__table__,
    "courses": Course.__table__,
    "units": Unit.__table__,
    "lessons": Lesson.__table__,
}
KEPT_ON_UPDATE = {"id", "created_at"}
# Counters the importer derives from the rows it lands; a stale value in a file must not win.
DERIVED_COLUMNS = {
    "course_categories": {"course_count"},
    "courses": {"total_lessons"},
    "units": {"total_lessons"},
}


@dataclass
class ImportReport:
    counts: dict[str, Counter] = field(
        default_factory=lambda: {t: Counter() for t in TABLES}
    )
    remapped_categories: int = 0
    ignored_columns: set[str] = field(default_factory=set)
    derived_rows: int = 0
    published: list[str] = field(default_factory=list)
    held_back: list[tuple[str, list[str]]] = field(default_factory=list)

    def total(self, outcome: str) -> int:
        return sum(c[outcome] for c in self.counts.values())

    def lines(self) -> list[str]:
        out = [
            f"  {table}: {c['inserted']} inserted, {c['updated']} updated, {c['skipped']} unchanged"
            for table, c in self.counts.items()
        ]
        out.append(f"  categories reused from target by name/slug: {self.remapped_categories}")
        out.append(f"  derived counters corrected: {self.derived_rows}")
        if self.ignored_columns:
            out.append(f"  columns in files but not in the schema (ignored): {sorted(self.ignored_columns)}")
        out.append(f"  courses published through the gate: {len(self.published)}")
        for title, blockers in self.held_back:
            out.append(f"  left unpublished: {title}: {'; '.join(blockers[:3])}" + (" ..." if len(blockers) > 3 else ""))
        return out


def load_course_dir(path: Path) -> list[dict[str, Any]]:
    documents = []
    for file in sorted(path.glob("*.json")):
        document = json.loads(file.read_text(encoding="utf-8"))
        if document.get("format") != FILE_FORMAT:
            raise ValueError(f"{file.name}: unsupported format {document.get('format')!r}")
        documents.append(document)
    return documents


def documents_from_monolith(payload: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    categories = {c["id"]: c for c in payload.get("course_categories", [])}
    documents = []
    for course in payload["courses"]:
        documents.append(
            {
                "format": FILE_FORMAT,
                "category": categories.get(course.get("category_id")),
                "course": course,
                "units": [u for u in payload["units"] if u["course_id"] == course["id"]],
                "lessons": [l for l in payload["lessons"] if l["course_id"] == course["id"]],
            }
        )
    return documents


def _coerce(column_type: Any, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict) and "__dt__" in value:
        return datetime.fromisoformat(value["__dt__"])
    if isinstance(column_type, GUID):
        return value if isinstance(value, uuid.UUID) else uuid.UUID(value)
    if isinstance(column_type, GUIDArray):
        return [v if isinstance(v, uuid.UUID) else uuid.UUID(v) for v in value]
    if isinstance(column_type, PortableJSON) and isinstance(value, str):
        return json.loads(value)
    return value


# Review state is the target database's own; a file (or an export that carried it) cannot grant it.
REVIEW_COLUMNS = {"review_status", "reviewed_by", "reviewed_at", "reviewed_content_hash"}


def _prepare(
    table: Table,
    row: dict[str, Any],
    report: ImportReport,
    extra: dict[str, Any] | None = None,
    trust_file_evidence: bool = False,
) -> dict[str, Any]:
    report.ignored_columns |= row.keys() - table.c.keys()
    skipped = DERIVED_COLUMNS.get(table.name, set()) | (REVIEW_COLUMNS if table.name == "lessons" else set())
    values = {k: _coerce(table.c[k].type, v) for k, v in row.items() if k in table.c and k not in skipped}
    if table.name == "lessons":
        content = sync_exercise_types(copy.deepcopy(values.get("content")))
        # A file cannot vouch for itself: its evidence keys are dropped and the lesson is
        # recorded as an import, unless the operator says the file's own evidence is trusted.
        if isinstance(content, dict) and not trust_file_evidence:
            content = {k: v for k, v in content.items() if k not in SERVER_KEYS}
        if isinstance(content, dict) and content_evidence.effective_provenance(content)["origin"] == "legacy":
            content["provenance"] = content_evidence.build_provenance("import")
        values["content"] = content
        values["total_exercises"] = count_exercises(content)
        values.update(extra or {})
    return values


async def _upsert(session: AsyncSession, table: Table, values: dict[str, Any], overwrite: bool) -> str:
    stmt = pg_insert(table).values(**values)
    if overwrite:
        changed = [k for k in values if k not in KEPT_ON_UPDATE]
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={k: stmt.excluded[k] for k in changed},
            where=or_(*[table.c[k].is_distinct_from(stmt.excluded[k]) for k in changed]),
        ).returning(literal_column("(xmax = 0)").label("inserted"))
        row = (await session.execute(stmt)).first()
        return "skipped" if row is None else ("inserted" if row.inserted else "updated")
    stmt = stmt.on_conflict_do_nothing(index_elements=["id"]).returning(table.c.id)
    return "inserted" if (await session.execute(stmt)).first() else "skipped"


async def _reuse_existing_category(session: AsyncSession, category: dict[str, Any]) -> uuid.UUID | None:
    table = CourseCategory.__table__
    return await session.scalar(
        select(table.c.id).where(
            or_(table.c.name == category["name"], table.c.slug == category.get("slug"))
        )
    )


async def refresh_derived_fields(
    session: AsyncSession, course_ids: set[uuid.UUID], category_ids: set[uuid.UUID]
) -> int:
    """Counters that raw SQL inserts bypass; touches only rows whose value is wrong."""
    fixed = 0
    unit, course, category = Unit.__table__, Course.__table__, CourseCategory.__table__
    lesson = Lesson.__table__

    def _lessons_in(column: Any, key: Any) -> Any:
        return select(func.count()).where(column == key).scalar_subquery()

    if course_ids:
        unit_count = _lessons_in(lesson.c.unit_id, unit.c.id)
        result = await session.execute(
            update(unit)
            .where(and_(unit.c.course_id.in_(course_ids), unit.c.total_lessons.is_distinct_from(unit_count)))
            .values(total_lessons=unit_count, updated_at=unit.c.updated_at)
        )
        fixed += result.rowcount
        course_count = _lessons_in(lesson.c.course_id, course.c.id)
        result = await session.execute(
            update(course)
            .where(and_(course.c.id.in_(course_ids), course.c.total_lessons.is_distinct_from(course_count)))
            .values(total_lessons=course_count, updated_at=course.c.updated_at)
        )
        fixed += result.rowcount
    if category_ids:
        published = (
            select(func.count())
            .where(course.c.category_id == category.c.id, course.c.is_published.is_(True))
            .scalar_subquery()
        )
        result = await session.execute(
            update(category)
            .where(and_(category.c.id.in_(category_ids), category.c.course_count.is_distinct_from(published)))
            .values(course_count=published, updated_at=category.c.updated_at)
        )
        fixed += result.rowcount
    return fixed


async def _withdraw_stale_approvals(session: AsyncSession, course_ids: set[uuid.UUID]) -> None:
    """An upsert replaces content under an approval; the stored hash no longer matches, so clear it."""
    lesson = Lesson.__table__
    rows = await session.execute(
        select(
            lesson.c.id,
            lesson.c.content,
            lesson.c.title,
            lesson.c.description,
            lesson.c.outcome,
            lesson.c.skill,
            lesson.c.pass_threshold,
            lesson.c.reviewed_content_hash,
        ).where(
            lesson.c.course_id.in_(course_ids), lesson.c.review_status == "approved"
        )
    )
    stale = [row.id for row in rows if row.reviewed_content_hash != content_evidence.lesson_hash(dict(row._mapping))]
    if stale:
        await session.execute(
            update(lesson)
            .where(lesson.c.id.in_(stale))
            .values(review_status="needs_review", reviewed_by=None, reviewed_at=None, reviewed_content_hash=None)
        )


async def import_documents(
    session: AsyncSession,
    documents: list[dict[str, Any]],
    *,
    overwrite: bool = False,
    restore_published: bool = False,
    restore_reason: str | None = None,
    trust_file_evidence: bool = False,
) -> ImportReport:
    """Insert course files by their own ids; with overwrite, upsert on id.

    Caller owns the transaction. Rows are never deleted, and users, enrolments and
    progress are never touched.

    A course the file calls published goes live only through the publish gate (every
    lesson reviewed, evidence in place); one that fails stays a draft and is listed in
    `report.held_back`. A course already live keeps its state. `restore_published`
    is the disaster-recovery path for a course MISSING from the target database: it
    puts back what was live, as the file says, marks its lessons `legacy` (they predate
    review) rather than approved, and writes a publish record naming `restore_reason`.
    A course that already exists, published or not, is gated like any other.
    """
    if restore_published and not (restore_reason or "").strip():
        raise ValueError("restore_published needs a reason, recorded in the publish record")
    report = ImportReport()
    touched_courses: set[uuid.UUID] = set()
    touched_categories: set[uuid.UUID] = set()
    category_map: dict[str, uuid.UUID] = {}

    async def put(name: str, row: dict[str, Any], course_id: Any, extra: dict[str, Any] | None = None) -> str:
        prepared = _prepare(TABLES[name], row, report, extra, trust_file_evidence)
        outcome = await _upsert(session, TABLES[name], prepared, overwrite)
        report.counts[name][outcome] += 1
        if outcome != "skipped" and course_id is not None:
            touched_courses.add(uuid.UUID(str(course_id)))
        return outcome

    for document in documents:
        category = document.get("category")
        if not category or category["id"] in category_map:
            continue
        table = CourseCategory.__table__
        exists = await session.scalar(select(table.c.id).where(table.c.id == uuid.UUID(category["id"])))
        reused = None if exists else await _reuse_existing_category(session, category)
        if reused:
            category_map[category["id"]] = reused
            report.remapped_categories += 1
            continue
        category_map[category["id"]] = uuid.UUID(category["id"])
        outcome = await _upsert(session, table, _prepare(table, category, report), overwrite)
        report.counts["course_categories"][outcome] += 1
        if outcome != "skipped":
            touched_categories.add(category_map[category["id"]])

    file_course_ids = [uuid.UUID(document["course"]["id"]) for document in documents]
    live = set(
        (
            await session.scalars(
                select(Course.__table__.c.id).where(
                    Course.__table__.c.id.in_(file_course_ids), Course.__table__.c.is_published.is_(True)
                )
            )
        ).all()
    )
    present = set(
        (
            await session.scalars(
                select(Course.__table__.c.id).where(Course.__table__.c.id.in_(file_course_ids))
            )
        ).all()
    )
    restoring = {cid for cid in file_course_ids if restore_published and cid not in present}
    to_gate: list[tuple[uuid.UUID, str]] = []

    for document in documents:
        course = dict(document["course"])
        if course.get("category_id") in category_map:
            course["category_id"] = str(category_map[course["category_id"]])
        course_id = uuid.UUID(course["id"])
        if course.get("is_published") and course_id not in restoring:
            course["is_published"] = course_id in live
            if course_id not in live:
                to_gate.append((course_id, course.get("title", str(course_id))))
        await put("courses", course, course["id"])
    for document in documents:
        for unit in document["units"]:
            await put("units", unit, unit["course_id"])
    for document in documents:
        for lesson in document["lessons"]:
            restored = uuid.UUID(document["course"]["id"]) in restoring and document["course"].get("is_published")
            await put("lessons", lesson, lesson["course_id"], {"review_status": "legacy"} if restored else None)

    if touched_courses:
        await _withdraw_stale_approvals(session, touched_courses)
    for document in documents:
        course_id = uuid.UUID(document["course"]["id"])
        if course_id in restoring and document["course"].get("is_published"):
            session.add(
                CoursePublishRecord(
                    course_id=course_id,
                    published_by=None,
                    published_at=datetime.now(timezone.utc),
                    gate_report={"mode": "restore_published", "ready": False},
                    overrides=[{"check": "restore_published", "reason": restore_reason.strip()}],
                    lesson_hashes={
                        lesson["id"]: content_evidence.content_hash(
                            sync_exercise_types(copy.deepcopy(_coerce(Lesson.__table__.c.content.type, lesson.get("content"))))
                        )
                        for lesson in document["lessons"]
                    },
                )
            )
            report.published.append(document["course"].get("title", str(course_id)))
    for course_id, title in to_gate:
        blockers = await content_evidence.publish_if_ready(session, course_id)
        if blockers:
            report.held_back.append((title, blockers))
        else:
            report.published.append(title)
            touched_courses.add(course_id)
        await session.flush()

    for document in documents:
        mapped = category_map.get(document["course"].get("category_id"))
        if mapped and uuid.UUID(document["course"]["id"]) in touched_courses:
            touched_categories.add(mapped)

    report.derived_rows = await refresh_derived_fields(session, touched_courses, touched_categories)
    return report
