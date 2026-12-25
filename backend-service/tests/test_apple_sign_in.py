"""Sign in with Apple: the token is Apple's, for this app, for this nonce; `sub` is the account key."""

import time
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import func, select

from app.core import apple_auth
from app.core.apple_auth import APPLE_ISSUER, hash_nonce
from app.core.config import settings
from app.models.user import User, UserAuthIdentity

URL = "/api/v1/auth/apple"
BUNDLE_ID = "com.example.lexilingo.test"
SERVICE_ID = "com.example.lexilingo.test.web"
KID = "test-kid-1"
RAW_NONCE = "raw-nonce-0123456789abcdef"

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwk(private_key, kid: str) -> dict:
    jwk = RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    return {**jwk, "kid": kid, "alg": "RS256", "use": "sig"}


def _token(*, key=_KEY, kid: str = KID, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": APPLE_ISSUER,
        "aud": BUNDLE_ID,
        "exp": now + 600,
        "iat": now,
        "sub": "000123.testsubject.0001",
        "email": "learner@example.com",
        "email_verified": "true",
        "nonce": hash_nonce(RAW_NONCE),
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


@pytest.fixture(autouse=True)
def _apple(monkeypatch):
    monkeypatch.setattr(settings, "APPLE_CLIENT_IDS", f"{BUNDLE_ID}, {SERVICE_ID}")
    apple_auth._cache.clear()
    with patch.object(apple_auth, "fetch_apple_jwks", autospec=True, return_value=[_jwk(_KEY, KID)]) as fetch:
        yield fetch
    apple_auth._cache.clear()


async def _sign_in(client, token: str, *, nonce: str = RAW_NONCE, **extra):
    return await client.post(URL, json={"identity_token": token, "raw_nonce": nonce, **extra})


def _reason(response) -> str | None:
    return ((response.json().get("error") or {}).get("details") or {}).get("reason")


async def _account(db, email: str, *, verified: bool = True, providers=("local",)) -> User:
    user = User(
        email=email, username=email.split("@")[0], hashed_password="original-hash",
        provider=list(providers), is_verified=verified, is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _identities(db) -> list[UserAuthIdentity]:
    return list((await db.execute(select(UserAuthIdentity))).scalars())


async def test_first_sign_in_creates_an_account_and_links_the_subject(async_client, db_session):
    response = await _sign_in(async_client, _token(), given_name="Ada", family_name="Lovelace")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["email"] == "learner@example.com" and body["access_token"] and body["refresh_token"]
    user = await db_session.scalar(select(User).where(User.email == "learner@example.com"))
    assert user.provider == ["apple"] and user.is_verified is True
    assert user.display_name == "Ada Lovelace"
    [identity] = await _identities(db_session)
    assert (identity.provider, identity.subject, identity.user_id) == ("apple", "000123.testsubject.0001", user.id)


async def test_a_later_sign_in_without_email_finds_the_account_by_subject(async_client, db_session):
    first = await _sign_in(async_client, _token())
    later = await _sign_in(async_client, _token(email=None, email_verified=None))

    assert later.status_code == 200, later.text
    assert later.json()["user_id"] == first.json()["user_id"]
    assert await db_session.scalar(select(func.count()).select_from(User)) == 1


async def test_the_web_service_id_is_an_accepted_audience(async_client):
    response = await _sign_in(async_client, _token(aud=SERVICE_ID))
    assert response.status_code == 200, response.text


async def test_a_verified_email_links_to_the_existing_account(async_client, db_session):
    user = await _account(db_session, "learner@example.com", verified=True)

    response = await _sign_in(async_client, _token())

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] == str(user.id)
    await db_session.refresh(user)
    assert "apple" in user.provider and "local" in user.provider
    [identity] = await _identities(db_session)
    assert identity.user_id == user.id


async def test_an_unverified_email_does_not_enter_an_existing_account(async_client, db_session):
    user = await _account(db_session, "learner@example.com")

    response = await _sign_in(async_client, _token(email_verified="false"))

    assert response.status_code == 409
    assert _reason(response) == "account_exists"
    await db_session.refresh(user)
    assert user.provider == ["local"]
    assert await _identities(db_session) == []


async def test_a_relay_email_creates_its_own_account(async_client, db_session):
    await _account(db_session, "learner@example.com")
    relay = "abc123xyz@privaterelay.appleid.com"

    response = await _sign_in(
        async_client, _token(sub="000999.relay.0001", email=relay, is_private_email="true")
    )

    assert response.status_code == 200, response.text
    assert response.json()["email"] == relay
    assert await db_session.scalar(select(func.count()).select_from(User)) == 2


async def test_a_relay_email_never_matches_an_existing_account(async_client, db_session):
    relay = "abc123xyz@privaterelay.appleid.com"
    user = await _account(db_session, relay)

    response = await _sign_in(async_client, _token(email=relay, is_private_email=True))

    assert response.status_code == 409
    assert _reason(response) == "account_exists"
    await db_session.refresh(user)
    assert user.provider == ["local"]


async def test_no_email_and_no_link_is_refused(async_client):
    response = await _sign_in(async_client, _token(email=None))
    assert response.status_code == 400
    assert _reason(response) == "apple_email_missing"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: _token(aud="com.someone.else"), id="wrong-aud"),
        pytest.param(lambda: _token(iss="https://accounts.google.com"), id="wrong-iss"),
        pytest.param(lambda: _token(exp=int(time.time()) - 3600, iat=int(time.time()) - 7200), id="expired"),
        pytest.param(lambda: _token(iat=int(time.time()) + 3600, exp=int(time.time()) + 7200), id="iat-future"),
        pytest.param(lambda: _token(nonce=hash_nonce("another-nonce-0123456789")), id="bad-nonce"),
        pytest.param(lambda: _token(nonce=None), id="no-nonce"),
        pytest.param(lambda: _token(key=_OTHER_KEY), id="bad-signature"),
        pytest.param(lambda: _token(kid="unknown-kid"), id="unknown-kid"),
        pytest.param(lambda: "not-a-jwt", id="malformed"),
    ],
)
async def test_a_token_that_is_not_ours_is_refused(async_client, db_session, token):
    response = await _sign_in(async_client, token())

    assert response.status_code == 401, response.text
    assert _reason(response) == "invalid_apple_token"
    assert await db_session.scalar(select(func.count()).select_from(User)) == 0


async def test_an_hs256_token_signed_with_the_public_key_is_refused(async_client):
    now = int(time.time())
    forged = jwt.encode(
        {"iss": APPLE_ISSUER, "aud": BUNDLE_ID, "exp": now + 600, "iat": now, "sub": "x",
         "nonce": hash_nonce(RAW_NONCE)},
        "shared-secret-0123456789abcdef0123456789",
        algorithm="HS256",
        headers={"kid": KID},
    )
    response = await _sign_in(async_client, forged)
    assert response.status_code == 401


async def test_not_configured_answers_503(async_client, monkeypatch):
    monkeypatch.setattr(settings, "APPLE_CLIENT_IDS", "")
    response = await _sign_in(async_client, _token())
    assert response.status_code == 503
    assert _reason(response) == "apple_not_configured"


async def test_keys_are_cached_and_refetched_for_a_rotated_kid(async_client, _apple):
    assert (await _sign_in(async_client, _token())).status_code == 200
    assert (await _sign_in(async_client, _token())).status_code == 200
    assert _apple.call_count == 1

    # Apple rotated: a new kid appears. The refetch is rate-limited, so move past the window.
    _apple.return_value = [_jwk(_KEY, KID), _jwk(_OTHER_KEY, "test-kid-2")]
    apple_auth._cache._fetched_at -= apple_auth.UNKNOWN_KID_REFETCH_SECONDS + 1
    response = await _sign_in(async_client, _token(key=_OTHER_KEY, kid="test-kid-2"))
    assert response.status_code == 200, response.text
    assert _apple.call_count == 2


async def test_an_unknown_kid_does_not_refetch_inside_the_window(async_client, _apple):
    assert (await _sign_in(async_client, _token())).status_code == 200
    for _ in range(3):
        assert (await _sign_in(async_client, _token(kid="forged"))).status_code == 401
    assert _apple.call_count == 1


async def test_unreachable_keys_answer_503(async_client, _apple):
    import httpx

    _apple.side_effect = httpx.ConnectError("down")
    response = await _sign_in(async_client, _token())
    assert response.status_code == 503
    assert _reason(response) == "apple_keys_unavailable"


async def test_an_inactive_account_is_refused(async_client, db_session):
    assert (await _sign_in(async_client, _token())).status_code == 200
    user = await db_session.scalar(select(User).where(User.email == "learner@example.com"))
    user.is_active = False
    await db_session.commit()

    response = await _sign_in(async_client, _token(email=None))
    assert response.status_code == 403


async def test_account_deletion_removes_the_link(async_client, db_session):
    from app.services.user_deletion_service import permanently_delete_user

    assert (await _sign_in(async_client, _token())).status_code == 200
    user = await db_session.scalar(select(User).where(User.email == "learner@example.com"))
    await permanently_delete_user(db_session, user)
    await db_session.commit()

    assert await _identities(db_session) == []
