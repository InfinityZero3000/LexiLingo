"""Practice file adapters, independent review checks and atomic draft writes."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.database import Base, get_db
from app.models.course import Course, Lesson, Unit
from app.routes import admin_course_import

ROOT = "/admin/courses/practice"
ADMIN_ID = uuid4()
TABLES = (Course, Unit, Lesson)
CSV = (
    "\ufeffunit,lesson,question,answer,options,reading\n"
    'Time,Today,"Today, I ___ happy.",am,am|is,Today is Monday.\n'
    "Time,Tomorrow,We will ___ home.,go,,\n"
)


@pytest.fixture
async def client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all, tables=[m.__table__ for m in TABLES]
        )
    api = FastAPI()
    api.include_router(admin_course_import.router)

    async def session():
        async with AsyncSession(engine) as db:
            yield db

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[admin_course_import.require_courses] = lambda: SimpleNamespace(
        id=ADMIN_ID
    )
    monkeypatch.setattr(admin_course_import, "invalidate_course_caches", AsyncMock())
    try:
        async with AsyncClient(
            transport=ASGITransport(app=api), base_url="http://test"
        ) as http:
            yield http, engine
    finally:
        await engine.dispose()


async def parse(http, name, content):
    response = await http.post(f"{ROOT}/parse", files={"file": (name, content)})
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def check(http, rows):
    course = dict(
        title="Time",
        level="A2",
        source="Original lessons",
        credit="Test author",
        license="CC BY",
        rows=rows,
    )
    response = await http.post(f"{ROOT}/check", json=course)
    assert response.status_code == 200, response.text
    report = response.json()["data"]
    review = dict(
        course=course,
        digest=report["digest"],
        answers=[row["answer"] for row in rows],
        acknowledged=[warning["row"] for warning in report["warnings"]],
        rights=True,
    )
    return report, review


async def test_reviewed_csv_persists_and_reordered_copy_is_rejected(client):
    http, engine = client
    rows = await parse(http, "test.csv", CSV)
    assert rows[0]["question"] == "Today, I {blank} happy."
    assert rows[0]["options"] == ["am", "is"]
    report, review = await check(http, rows)
    assert report["errors"] == []
    response = await http.post(f"{ROOT}/import", json=review)
    assert response.status_code == 200, response.text
    _, copy = await check(http, rows[::-1])
    assert (await http.post(f"{ROOT}/import", json=copy)).status_code == 409
    async with AsyncSession(engine) as db:
        course = (await db.scalars(select(Course))).one()
        assert not course.is_published
        assert str(course.id) == response.json()["data"]["id"]
        unit = (await db.scalars(select(Unit))).one()
        assert unit.total_lessons == course.total_lessons == 2
        lessons = (await db.scalars(select(Lesson).order_by(Lesson.order_index))).all()
        assert lessons[0].description == rows[0]["reading"]
        reading = lessons[0].content["exercises"][0]
        assert reading["ui_type"] == "reading_comprehension"
        assert reading["question"].startswith(rows[0]["reading"])
        for lesson, row in zip(lessons, rows, strict=True):
            assert lesson.review_status == "needs_review"
            assert lesson.content["provenance"]["origin"] == "import"
            audit = lesson.content["import_review"]
            assert audit["checked_by"] == str(ADMIN_ID)
            assert audit["digest"] == report["digest"]
            assert audit["rights_confirmed"] is True
            assert lesson.content["license"] == "CC BY"
            assert lesson.content["exercises"][0]["correct_answer"] == row["answer"]


async def test_tsv_mdx_and_grammar_gym(client):
    http, _ = client
    tsv = "unit\tlesson\tquestion\tanswer\nTime\tToday\tI ___ happy.\tam"
    mdx = "# Time\n## Today\n| I \u200b happy. · Completa: be | am |"
    rows = await parse(http, "english.tsv", tsv)
    assert rows == await parse(http, "english.mdx", mdx)
    assert rows == await parse(http, "english.json", json.dumps(rows))
    gym = dict(
        title="Time",
        questions=[
            dict(
                type="mc",
                q="I ___ happy.",
                options=["am", "is"],
                answer="am",
                why="First person",
            ),
            dict(type="fill", q="We ___ happy.", answer=["are", "were"]),
        ],
    )
    cards = await parse(http, "topic.json", json.dumps(gym))
    assert cards[0]["options"] == ["am", "is"]
    assert cards[0]["explanation"] == "First person"
    assert "are" in cards[1]["answer"] and "were" in cards[1]["answer"]
    report, _ = await check(http, cards)
    assert [e["row"] for e in report["errors"]] == [2]


async def test_reject_malformed_files_and_limits(client):
    http, _ = client
    for name, data in [
        ("bad.csv", b"\xff"),
        ("bad.csv", CSV + "missing,column\n"),
        ("bad.mdx", "| no headings · Completa: be | am |"),
        ("bad.json", '[{"answer":"yes","answer":"no"}]'),
        ("bad.json", '[{"options":[false]}]'),
        ("bad.json", '[{"review_status":"approved"}]'),
        ("bad.json", json.dumps([{}] * 501)),
        ("bad.json", '{"title":"Time","questions":[{"type":"fill","answer":"no"}]}'),
    ]:
        response = await http.post(f"{ROOT}/parse", files={"file": (name, data)})
        assert response.status_code == 422, name
    large = b"x" * (5 * 1024 * 1024 + 1)
    assert (
        await http.post(f"{ROOT}/parse", files={"file": ("large.csv", large)})
    ).status_code == 413


async def test_review_cannot_skip_warning_answer_or_identity_checks(client):
    http, engine = client
    rows = await parse(http, "test.csv", CSV)
    rows[1]["explanation"] = "Qzxvvzxzz"
    report, review = await check(http, rows)
    assert not report["errors"]
    assert review["acknowledged"] == [2]
    for change in [
        {"rights": False},
        {"acknowledged": []},
        {"answers": ["am"]},
        {"answers": ["am", "went"]},
        {"checked_by": str(uuid4())},
        {"course": {**review["course"], "title": "Edited"}},
        {"course": {**review["course"], "is_published": True}},
    ]:
        result = await http.post(f"{ROOT}/import", json={**review, **change})
        assert result.status_code == 422, change
    async with AsyncSession(engine) as db:
        for model in TABLES:
            assert await db.scalar(select(model)) is None
    assert (await http.post(f"{ROOT}/import", json=review)).status_code == 200


async def test_block_invalid_second_row_even_with_matching_digest(client):
    http, engine = client
    first, second = await parse(http, "test.csv", CSV)
    for patch in [
        {"reading": "<script>alert(1)</script>"},
        {"answer": "go\u200b"},
        {"question": "Today, I {blank} happy.", "reading": first["reading"]},
        {"options": ["go", "GO"]},
        {"options": ["went", "gone"]},
        {"question": "I {blank} go {blank}."},
    ]:
        report, review = await check(http, [first, {**second, **patch}])
        assert [error["row"] for error in report["errors"]] == [2]
        assert (await http.post(f"{ROOT}/import", json=review)).status_code == 422
    async with AsyncSession(engine) as db:
        for model in TABLES:
            assert await db.scalar(select(model)) is None


async def test_incorrect_but_present_key_and_spelling(client):
    http, _ = client
    rows = [
        dict(
            unit="A",
            lesson="B",
            question="She's good {blank} maths.",
            options=["on", "at"],
            answer="on",
        ),
        dict(unit="A", lesson="B", question="I will {blank} it.", answer="recieve"),
    ]
    report, review = await check(http, rows)
    assert [e["row"] for e in report["errors"]] == [1, 2]
    assert (await http.post(f"{ROOT}/import", json=review)).status_code == 422


async def test_invalid_signature(client):
    http, _ = client
    _, review = await check(http, await parse(http, "test.csv", CSV))
    review["digest"] = "0" * 64
    assert (await http.post(f"{ROOT}/import", json=review)).status_code == 422


async def test_same_stem_different_reading_and_mixed_context(client):
    http, _ = client
    first, _ = await parse(http, "test.csv", CSV)
    second = {**first, "lesson": "Another reading", "reading": "It is Tuesday."}
    report, review = await check(http, [first, second])
    assert not report["errors"]
    assert (await http.post(f"{ROOT}/import", json=review)).status_code == 200
    mixed = {**first, "reading": "", "question": "You {blank} happy."}
    report, _ = await check(http, [first, mixed])
    assert report["errors"][0]["row"] == 2
