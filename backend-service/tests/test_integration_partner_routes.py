"""The partner API calls learner route handlers with current_user=None.

A change to one of those handlers that starts reading the user breaks the
partner route with a 500 and nothing else notices. Every partner path that reads
the database is called here for real; every path is listed in one of two sets.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course_category import CourseCategory
from app.routes.integrations import router as partner_router
from tests.test_integration_courses_api import RAW_KEY, _seed_partner_key

BASE = "/api/v1/integrations"

DB_COVERED = {
    "/courses",
    "/courses/{course_id}",
    "/categories",
    "/categories/{category_id}",
    "/categories/slug/{slug}",
    "/categories/{category_id}/courses",
    "/lessons/{lesson_id}/content",
    "/lessons/{lesson_id}/context",
    "/vocabulary/word-of-day",
    "/vocabulary/items",
    "/vocabulary/items/{vocabulary_id}",
    "/games/categories",
}
# Reason: these proxy an upstream (news, podcast, book and YouTube APIs) and are
# covered by their own route tests with the upstream mocked.
EXTERNAL_ONLY = {
    "/news",
    "/news/categories",
    "/news/{article_id}/quiz",
    "/podcasts/search",
    "/podcasts/curated",
    "/podcasts/episodes",
    "/books/recommended",
    "/books/search",
    "/books/browse",
    "/books/{book_id}/quiz",
    "/youtube/channels",
    "/youtube/search",
    "/youtube/captions/{video_id}",
    "/youtube/channels/{channel_id}/videos",
}


def test_every_partner_route_is_classified() -> None:
    paths = {route.path for route in partner_router.routes}
    assert not DB_COVERED & EXTERNAL_ONLY
    unclassified = sorted(paths - DB_COVERED - EXTERNAL_ONLY)
    gone = sorted((DB_COVERED | EXTERNAL_ONLY) - paths)
    assert not unclassified, (
        "New partner route: call it in test_partner_routes_that_read_the_db_answer, "
        f"or add it to EXTERNAL_ONLY with a reason: {unclassified}"
    )
    assert not gone, f"Partner routes removed; drop them here too: {gone}"


@pytest.mark.asyncio
async def test_partner_routes_that_read_the_db_answer(
    async_client: AsyncClient,
    db_session: AsyncSession,
    test_lesson,
    test_course,
    test_vocabulary,
) -> None:
    await _seed_partner_key(db_session)
    # The shared fixture predates CEFR levels; the course response refuses "beginner".
    test_course.level = "A1"
    category = CourseCategory(name="Partner Test", slug="partner-test")
    db_session.add(category)
    await db_session.commit()
    await db_session.refresh(category)

    values = {
        "course_id": test_course.id,
        "category_id": category.id,
        "slug": category.slug,
        "lesson_id": test_lesson.id,
        "vocabulary_id": test_vocabulary.id,
    }
    headers = {"X-LexiLingo-API-Key": RAW_KEY}
    failures = []
    for path in sorted(DB_COVERED):
        response = await async_client.get(BASE + path.format(**values), headers=headers)
        if response.status_code != 200:
            failures.append(f"{path}: {response.status_code} {response.text[:200]}")
    assert not failures, "\n".join(failures)
