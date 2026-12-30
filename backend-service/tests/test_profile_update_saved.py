"""PUT /users/me through sessions configured like production, read back in a new session."""

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal, get_db
from app.main import app
from app.models.proficiency import UserLevelHistory, UserProficiencyProfile
from app.models.user import User
from app.schemas.user import UserUpdate
from app.services.xp_service import award_xp_transaction, lock_reward_user

ME = "/api/v1/users/me"

ONBOARDING = {"interests": ["music", "travel"], "daily_minutes": 15, "experience": "basic"}
FIELDS = {
    "display_name": "New Name",
    "avatar_url": "https://api.dicebear.com/9.x/avataaars/png?seed=Kai",
    "native_language": "fr",
    "target_language": "de",
    "lexi_reply_language": "native",
    "level": "B1",
    "cefr_level": "B2",
    "goal": "career",
    "interest": "music",
    "onboarding_profile": ONBOARDING,
    "is_onboarding_completed": True,
    "profile_visibility": "private",
    "timezone": "Europe/Paris",
}


@pytest.fixture
def sessions(db_engine) -> async_sessionmaker[AsyncSession]:
    options = {**AsyncSessionLocal.kw, "bind": db_engine}
    assert options["autoflush"] is False
    return async_sessionmaker(class_=AsyncSession, **options)


@pytest.fixture
async def client(sessions):
    async def production_get_db():
        async with sessions() as session:
            yield session
            await session.commit()

    app.dependency_overrides[get_db] = production_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def _stored(sessions, user_id) -> User:
    async with sessions() as db:
        return await db.get(User, user_id)


def _assert_saved(user: User, field: str, sent: object) -> None:
    value = getattr(user, field)
    if isinstance(sent, dict):
        assert sent.items() <= value.items(), field
    else:
        assert value == sent, field


def test_every_update_field_has_a_case():
    assert set(FIELDS) == set(UserUpdate.model_fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", sorted(FIELDS))
async def test_each_field_is_stored(client, sessions, test_user, auth_headers, field):
    r = await client.put(ME, headers=auth_headers, json={field: FIELDS[field]})
    assert r.status_code == 200, r.text
    _assert_saved(await _stored(sessions, test_user.id), field, FIELDS[field])


@pytest.mark.asyncio
async def test_all_fields_together_are_stored(client, sessions, test_user, auth_headers):
    body = {k: v for k, v in FIELDS.items() if k != "cefr_level"}
    r = await client.put(ME, headers=auth_headers, json=body)
    assert r.status_code == 200, r.text
    user = await _stored(sessions, test_user.id)
    for field, sent in body.items():
        _assert_saved(user, field, sent)


@pytest.mark.asyncio
async def test_level_agrees_on_the_user_and_the_profile(client, sessions, test_user, auth_headers):
    for level in ("B1", "A2"):
        r = await client.put(ME, headers=auth_headers, json={"level": level, "display_name": level})
        assert r.status_code == 200, r.text
        async with sessions() as db:
            user = await db.get(User, test_user.id)
            profile = await db.scalar(
                select(UserProficiencyProfile).where(UserProficiencyProfile.user_id == test_user.id)
            )
            assert (user.level, profile.assessed_level, user.display_name) == (level, level, level)
            assert user.certified_level is None
    async with sessions() as db:
        assert await db.scalar(select(func.count(UserLevelHistory.id))) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["native_language", "target_language"])
async def test_language_is_bounded_by_its_column(client, sessions, test_user, auth_headers, field):
    r = await client.put(ME, headers=auth_headers, json={field: "x" * 11})
    assert r.status_code == 422
    r = await client.put(ME, headers=auth_headers, json={field: "x" * 10})
    assert r.status_code == 200, r.text
    assert getattr(await _stored(sessions, test_user.id), field) == "x" * 10


@pytest.mark.asyncio
async def test_avatar_url_is_bounded_by_its_column(client, sessions, test_user, auth_headers):
    prefix = "https://api.dicebear.com/"
    limit = User.__table__.c.avatar_url.type.length
    r = await client.put(ME, headers=auth_headers, json={"avatar_url": prefix.ljust(limit + 1, "a")})
    assert r.status_code == 422
    longest = prefix.ljust(limit, "a")
    r = await client.put(ME, headers=auth_headers, json={"avatar_url": longest})
    assert r.status_code == 200, r.text
    assert (await _stored(sessions, test_user.id)).avatar_url == longest


@pytest.mark.asyncio
async def test_reward_lock_refuses_unsaved_user_changes(sessions, test_user):
    async with sessions() as db:
        user = await db.get(User, test_user.id)
        user.display_name = "Unsaved"
        with pytest.raises(RuntimeError, match="display_name"):
            await lock_reward_user(db, user)
        assert user.display_name == "Unsaved"
        await db.flush()
        locked = await lock_reward_user(db, user)
        assert locked is user and locked.display_name == "Unsaved"


@pytest.mark.asyncio
async def test_two_awards_in_one_transaction_pass_the_lock(sessions, test_user):
    async with sessions() as db:
        user = await db.get(User, test_user.id)
        for source_id in ("first", "second"):
            await award_xp_transaction(
                db=db, user=user, source="achievement", base_xp=30, source_id=source_id, commit=False
            )
        with pytest.raises(HTTPException):
            await award_xp_transaction(
                db=db, user=user, source="achievement", base_xp=30, source_id="second", commit=False
            )
        await db.commit()
    assert (await _stored(sessions, test_user.id)).total_xp == 60
