"""GET /users/me/bootstrap — Home and Profile reads in one request."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, release_read_transaction
from app.core.dependencies import get_current_user
from app.models.user import User
from app.routes import challenges, courses, gamification, progress, proficiency, users, xp
from app.schemas.common import ApiResponse
from app.services.bootstrap_bundle import Section, run_sections
from app.services.request_facts import shared_facts

router = APIRouter()

ENROLLED_PAGE_SIZE = 10


def build_sections(user: User) -> list[Section]:
    return [
        Section("user", "/users/me", lambda db: users.get_current_user_profile(current_user=user, db=db)),
        Section("level_full", "/users/me/level-full", lambda db: users.get_user_level_full(current_user=user, db=db)),
        Section("streak", "/progress/streak", lambda db: progress.get_my_streak(db=db, current_user=user)),
        Section("weekly_progress", "/progress/weekly", lambda db: progress.get_weekly_progress(db=db, current_user=user)),
        Section(
            "enrolled_courses",
            f"/courses/enrolled?page=1&page_size={ENROLLED_PAGE_SIZE}",
            lambda db: courses.get_enrolled_courses(page=1, page_size=ENROLLED_PAGE_SIZE, db=db, current_user=user),
        ),
        Section("daily_challenges", "/challenges/daily", lambda db: challenges.get_daily_challenges(db=db, current_user=user)),
        Section("wallet", "/gamification/wallet", lambda db: gamification.get_my_wallet(db=db, current_user=user)),
        Section("xp_profile", "/xp/profile", lambda db: xp.get_xp_profile(db=db, current_user=user)),
        Section("proficiency_profile", "/proficiency/profile", lambda db: proficiency.get_proficiency_profile(db=db, current_user=user)),
    ]


@router.get("/me/bootstrap", response_model=ApiResponse[dict])
async def get_my_bootstrap(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Each section is the body its own endpoint returns, with that endpoint's path, so a client can serve those reads from it."""
    with shared_facts(db):
        sections = await run_sections(db, build_sections(current_user), shared=(current_user,))
    await release_read_transaction(db)
    return ApiResponse(
        success=True,
        message="Bootstrap retrieved successfully",
        data={"generated_at": datetime.now(timezone.utc).isoformat(), "sections": sections},
    )
