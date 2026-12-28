"""What one learner sees of another, who is hidden, and what reaches the feed."""

import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select, text

from app.core.firebase_auth import _generate_unique_username
from app.core.learner_time import learner_clock
from app.core.public_profile import public_name, public_username
from app.models.gamification import Achievement, ActivityFeed, UserAchievement, UserFollowing
from app.models.progress import Streak
from app.models.user import User
from app.schemas.gamification import WalletTransactionResponse
from app.services.apple_sign_in import user_for_apple_claims
from app.services.social_feed import publish_streak
from app.services.xp_service import award_xp_transaction

API = "/api/v1"


async def _learner(db, name="Mai Tran", **fields) -> User:
    tag = uuid.uuid4().hex[:8]
    fields = {"email": f"{tag}@mail.test", "username": f"user_{tag}", **fields}
    user = User(hashed_password="x", display_name=name, is_active=True, is_verified=True, **fields)
    db.add(user)
    await db.commit()
    return user


async def _hide(db, user) -> None:
    user.profile_visibility = "private"
    await db.commit()


async def _get(client, headers, path, status=200):
    response = await client.get(f"{API}{path}", headers=headers)
    assert response.status_code == status, response.text
    return response.json()


async def test_the_profile_shows_level_streak_and_badges_and_nothing_private(
    async_client, auth_headers, db_session, test_user
):
    other = await _learner(db_session, total_xp=120, email="mai.secret@mail.test", username="mai.secret")
    badge = Achievement(name="First steps", description="Pass a lesson", condition_type="lesson_complete")
    db_session.add(badge)
    await db_session.flush()
    db_session.add_all([
        UserAchievement(user_id=other.id, achievement_id=badge.id),
        Streak(user_id=other.id, current_streak=4, longest_streak=9, last_activity_date=learner_clock(other).today),
        UserFollowing(follower_id=test_user.id, following_id=other.id),
    ])
    await db_session.commit()

    body = await _get(async_client, auth_headers, f"/gamification/users/{other.id}/profile")
    data = body["data"]
    assert (data["display_name"], data["current_streak"], data["followers"]) == ("Mai Tran", 4, 1)
    assert data["is_following"] is True and data["is_self"] is False
    assert [b["name"] for b in data["badges"]] == ["First steps"] and data["badge_count"] == 1
    assert "mai.secret" not in str(body) and "mail.test" not in str(body)


async def test_a_private_account_is_hidden_everywhere(async_client, auth_headers, db_session, test_user):
    other = await _learner(db_session, "Quiet Owl")
    follower = await _learner(db_session, "Open Fox")
    db_session.add_all([
        UserFollowing(follower_id=test_user.id, following_id=other.id),
        UserFollowing(follower_id=other.id, following_id=follower.id),
        ActivityFeed(user_id=other.id, activity_type="level_up", message="Reached level 2."),
    ])
    await db_session.commit()
    paths = ["/gamification/feed", "/users/search?q=Quiet", f"/gamification/users/{follower.id}/followers"]
    for path in paths:
        assert "Quiet Owl" in str(await _get(async_client, auth_headers, path)), path

    await _hide(db_session, other)
    for path in [*paths, "/gamification/users/suggestions?limit=30"]:
        assert "Quiet Owl" not in str(await _get(async_client, auth_headers, path)), path
    hidden = await _get(async_client, auth_headers, f"/gamification/users/{other.id}/profile", 404)
    missing = await _get(async_client, auth_headers, f"/gamification/users/{uuid.uuid4()}/profile", 404)
    assert hidden["error"]["message"] == missing["error"]["message"]
    await _get(async_client, auth_headers, f"/gamification/users/{other.id}/followers", 404)
    # Someone already followed stays on the learner's own list, so they can still be unfollowed.
    own = await _get(async_client, auth_headers, f"/gamification/users/{test_user.id}/following")
    assert "Quiet Owl" in str(own)


async def test_a_private_account_cannot_be_followed(async_client, auth_headers, db_session):
    other = await _learner(db_session)
    await _hide(db_session, other)
    response = await async_client.post(f"{API}/gamification/users/{other.id}/follow", headers=auth_headers)
    assert response.status_code == 404


async def test_a_learner_switches_their_own_profile(async_client, auth_headers, db_session, test_user):
    for value in ("private", "public"):
        response = await async_client.put(
            f"{API}/users/me", headers=auth_headers, json={"profile_visibility": value}
        )
        assert response.status_code == 200 and response.json()["profile_visibility"] == value
    bad = await async_client.put(f"{API}/users/me", headers=auth_headers, json={"profile_visibility": "friends"})
    assert bad.status_code == 422
    # A null leaves the choice as it was.
    none = await async_client.put(f"{API}/users/me", headers=auth_headers, json={"profile_visibility": None})
    assert none.status_code == 200 and none.json()["profile_visibility"] == "public"


@pytest.mark.parametrize("username", ["linh.pham", "linh.pham3", "linh.pham@mail.test"])
async def test_a_username_made_from_an_email_is_not_shown_or_found(
    async_client, auth_headers, db_session, username
):
    other = await _learner(db_session, None, email="linh.pham@mail.test", username=username)
    assert "linh" not in public_username(other) and "linh" not in public_name(other)
    assert await _get(async_client, auth_headers, "/users/search?q=linh") == []


async def test_a_new_social_account_gets_no_username_from_its_email(db_session):
    assert (await _generate_unique_username(db_session, "Đỗ Minh Anh")).startswith("o_minh_anh_")
    assert (await _generate_unique_username(db_session, None)).startswith("learner_")


async def test_a_wildcard_does_not_list_everyone(async_client, auth_headers, db_session):
    await _learner(db_session)
    assert await _get(async_client, auth_headers, "/users/search?q=%25") == []


async def test_a_level_up_reaches_the_feed_once_and_only_with_its_xp(db_session, test_user):
    async def lines():
        return list(await db_session.scalars(
            select(ActivityFeed).where(ActivityFeed.user_id == test_user.id, ActivityFeed.activity_type == "level_up")
        ))

    user_id = test_user.id
    await award_xp_transaction(
        db=db_session, user=test_user, source="game", base_xp=50, source_id="g0", commit=False
    )
    await db_session.rollback()
    test_user = await db_session.get(User, user_id)
    test_user.total_xp = 99
    await db_session.commit()
    before = len(await lines())
    await award_xp_transaction(db=db_session, user=test_user, source="game", base_xp=50, source_id="g1")
    after = await lines()
    assert len(after) == before + 1 and after[-1].activity_data == {"level": test_user.numeric_level}


async def test_only_milestones_of_a_streak_are_told(db_session, test_user):
    for day in (0, 1, 6, 7, 8, 30, 365, 730):
        publish_streak(db_session, test_user.id, day)
    await db_session.flush()
    told = await db_session.scalars(
        select(ActivityFeed.activity_data).where(ActivityFeed.activity_type == "streak_milestone")
    )
    assert sorted(d["days"] for d in told) == [7, 30, 365, 730]


async def test_an_old_backend_can_still_create_accounts(db_session):
    """The previous image inserts users without the new column while a deploy rolls out."""
    default = await db_session.scalar(text(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_name = 'users' AND column_name = 'profile_visibility'"
    ))
    assert "public" in default


@pytest.mark.parametrize("email", ["linh.pham.93@gmail.test", "x7k2mdq9zz@privaterelay.appleid.com"])
async def test_a_social_sign_up_without_a_name_gets_nothing_from_the_address(db_session, email):
    claims = {"sub": uuid.uuid4().hex, "email": email, "email_verified": "true"}
    apple = (await user_for_apple_claims(db_session, claims)).user
    local = email.split("@")[0]
    assert apple.display_name is None
    for shown in (public_name(apple), public_username(apple)):
        assert local not in shown and local.replace(".", "_") not in shown


async def test_google_without_a_name_gets_nothing_from_the_address(async_client, db_session):
    info = {"email": "linh.pham.94@gmail.test", "email_verified": True}
    with patch("app.core.security.verify_google_token", autospec=True, return_value=info):
        response = await async_client.post(f"{API}/auth/google", json={"id_token": "t", "source": "app"})
    assert response.status_code == 200, response.text
    user = await db_session.scalar(select(User).where(User.email == info["email"]))
    assert "linh" not in public_name(user) + public_username(user)


def test_a_name_copied_from_the_address_is_not_shown_and_a_written_one_is():
    def named(name):
        return public_name(User(id=uuid.uuid4(), email="tran@mail.test", username="tran1", display_name=name))

    assert named("tran").startswith("learner_") and named("tran2").startswith("learner_")
    assert named("Tran") == "Tran" and named("Tran Mai") == "Tran Mai"


async def test_a_hidden_match_does_not_use_up_the_search_limit(async_client, auth_headers, db_session):
    await _learner(db_session, "Decoy", username="linhphamdecoy", total_xp=0)
    path = "/users/search?q=linhpham&limit=1"
    before = await _get(async_client, auth_headers, path)
    await _learner(db_session, "Hidden Person", username="linhpham", email="linhpham@mail.test", total_xp=500)
    after = await _get(async_client, auth_headers, path)
    assert "linhphamdecoy" in str(before) and after == before


async def test_going_private_hides_progress_from_followers_and_counts(
    async_client, auth_headers, db_session, test_user
):
    other, target = await _learner(db_session, "Quiet Owl", total_xp=777, rank="gold"), await _learner(db_session)
    db_session.add_all([
        UserFollowing(follower_id=test_user.id, following_id=other.id),
        UserFollowing(follower_id=other.id, following_id=target.id),
        Streak(user_id=other.id, current_streak=4, longest_streak=9, last_activity_date=learner_clock(other).today),
    ])
    await _hide(db_session, other)
    publish_streak(db_session, other.id, 7)
    await db_session.commit()

    own = str(await _get(async_client, auth_headers, f"/gamification/users/{test_user.id}/following"))
    assert "Quiet Owl" in own and "777" not in own and "gold" not in own and "'current_streak': 4" not in own
    profile = await _get(async_client, auth_headers, f"/gamification/users/{target.id}/profile")
    assert profile["data"]["followers"] == 0

    other.profile_visibility = "public"
    await db_session.commit()
    assert "7-day" not in str(await _get(async_client, auth_headers, "/gamification/feed"))


def test_an_old_referral_row_does_not_name_the_invited_account():
    row = WalletTransactionResponse(
        id=uuid.uuid4(), transaction_type="earn", amount=50, balance_after=50, source="referral_reward",
        description="Referral reward for inviting linh.pham", created_at=datetime.now(timezone.utc),
    )
    assert row.description == "Referral reward for inviting a friend"


async def test_a_private_learner_still_sees_their_own_moments(async_client, auth_headers, db_session, test_user):
    await _hide(db_session, test_user)
    publish_streak(db_session, test_user.id, 7)
    await db_session.commit()
    assert "7-day" in str(await _get(async_client, auth_headers, "/gamification/feed"))
