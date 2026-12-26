"""Referral claims against a real Postgres, not a MagicMock session.

The old claim built WalletTransaction rows without wallet_id or balance_after —
both NOT NULL — so every real claim died with an IntegrityError on commit while
the mocked suite stayed green. These run the whole route on the test database.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.security import create_access_token
from app.models.gamification import UserWallet, WalletTransaction
from app.models.user import User

BASE = "/api/v1/referral"
_HASH = "$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewY5GyYzS6NzE3Fu"


async def _user(db, name, *, code=None, created_at=None, referred_by=None, email=None):
    user = User(
        email=email or f"{name}@example.com",
        username=name,
        hashed_password=_HASH,
        display_name=name,
        is_active=True,
        is_verified=True,
        referral_code=code,
        referred_by=referred_by,
    )
    if created_at is not None:
        user.created_at = created_at
    db.add(user)
    await db.commit()
    await db.refresh(user)
    # Plain values, not the ORM row: _gems() expires the session, and touching
    # an expired attribute afterwards triggers a sync lazy-load.
    return _U(user.id, user.referral_code)


class _U:
    def __init__(self, id, code):
        self.id = id
        self.code = code


def _auth(user):
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"}


async def _gems(db, user_id):
    db.expire_all()
    return (
        await db.execute(select(UserWallet.gems).where(UserWallet.user_id == user_id))
    ).scalar()


@pytest.mark.asyncio
async def test_claim_pays_both_and_creates_missing_wallets(async_client, db_session):
    referrer = await _user(db_session, "referrer", code="REFER123")
    newbie = await _user(db_session, "newbie")

    resp = await async_client.post(f"{BASE}/claim/REFER123", headers=_auth(newbie))

    assert resp.status_code == 200, resp.text
    assert resp.json()["gems_awarded"] == 50
    # Neither user had a wallet row; the old code skipped the gems and still
    # announced "you both received 50 gems".
    assert await _gems(db_session, referrer.id) == 50
    assert await _gems(db_session, newbie.id) == 50


@pytest.mark.asyncio
async def test_old_account_cannot_claim(async_client, db_session):
    await _user(db_session, "referrer2", code="REFER234")
    veteran = await _user(
        db_session,
        "veteran",
        created_at=datetime.now(timezone.utc) - timedelta(days=30),
    )

    resp = await async_client.post(f"{BASE}/claim/REFER234", headers=_auth(veteran))

    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_cannot_claim_the_code_of_someone_you_referred(async_client, db_session):
    a = await _user(db_session, "alice", code="ALICE123")
    await _user(db_session, "bob", code="BOBBY123", referred_by=a.id)

    resp = await async_client.post(f"{BASE}/claim/BOBBY123", headers=_auth(a))

    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_referrer_stops_being_paid_past_the_daily_cap(
    async_client, db_session, monkeypatch
):
    monkeypatch.setattr("app.routes.referral._MAX_REWARDED_REFERRALS_PER_DAY", 2)
    referrer = await _user(db_session, "farmer", code="FARM1234")

    for i in range(3):
        alt = await _user(db_session, f"alt{i}")
        resp = await async_client.post(f"{BASE}/claim/FARM1234", headers=_auth(alt))
        assert resp.status_code == 200, resp.text
        # The new account is always welcomed, cap or not.
        assert await _gems(db_session, alt.id) == 50

    assert await _gems(db_session, referrer.id) == 100  # 2 paid, third capped
    referred = (
        await db_session.execute(
            select(func.count(User.id)).where(User.referred_by == referrer.id)
        )
    ).scalar()
    assert referred == 3  # the link is still recorded


@pytest.mark.asyncio
async def test_every_transaction_row_is_complete(async_client, db_session):
    await _user(db_session, "ref5", code="REFER555")
    newbie = await _user(db_session, "newbie5")

    await async_client.post(f"{BASE}/claim/REFER555", headers=_auth(newbie))

    rows = (await db_session.execute(select(WalletTransaction))).scalars().all()
    assert len(rows) == 2
    assert all(r.wallet_id and r.balance_after == 50 for r in rows)


@pytest.mark.asyncio
async def test_two_claims_at_once_cannot_both_take_the_last_paid_slot(
    db_session, db_engine, monkeypatch
):
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.routes.referral import claim_referral_code

    monkeypatch.setattr("app.routes.referral._MAX_REWARDED_REFERRALS_PER_DAY", 1)
    referrer = await _user(db_session, "racer", code="RACE1234")
    alts = [await _user(db_session, f"racer_alt{i}") for i in range(2)]
    sessions = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def claim(alt):
        async with sessions() as db:
            await claim_referral_code(code="RACE1234", current_user=alt, db=db)

    await asyncio.gather(*(claim(alt) for alt in alts))
    assert await _gems(db_session, referrer.id) == 50


@pytest.mark.asyncio
async def test_link_is_built_on_the_public_app_url(async_client, db_session, monkeypatch):
    monkeypatch.setattr("app.routes.referral.settings.APP_PUBLIC_URL", "https://example.test/")
    user = await _user(db_session, "linker", code="LINK1234")

    resp = await async_client.get(f"{BASE}/my-code", headers=_auth(user))

    assert resp.status_code == 200, resp.text
    assert resp.json()["referral_link"] == "https://example.test/referral/LINK1234"


@pytest.mark.asyncio
async def test_default_link_points_at_www_lexilingo_me(async_client, db_session):
    user = await _user(db_session, "linker2", code="LINK5678")

    resp = await async_client.get(f"{BASE}/my-code", headers=_auth(user))

    assert resp.json()["referral_link"] == "https://www.lexilingo.me/referral/LINK5678"


@pytest.mark.asyncio
async def test_another_address_of_the_referrers_own_inbox_cannot_claim(
    async_client, db_session
):
    referrer = await _user(db_session, "main", code="MAIN1234", email="ab@googlemail.com")
    alt = await _user(db_session, "mainalt", email="A.b+x@gmail.com")

    resp = await async_client.post(f"{BASE}/claim/MAIN1234", headers=_auth(alt))

    assert resp.status_code == 400
    assert await _gems(db_session, referrer.id) is None
    assert await _gems(db_session, alt.id) is None


@pytest.mark.asyncio
async def test_one_inbox_pays_its_referrer_once(async_client, db_session):
    referrer = await _user(db_session, "host", code="HOST1234")
    first = await _user(db_session, "twin1", email="a.b+x@gmail.com")
    second = await _user(db_session, "twin2", email="ab@googlemail.com")

    for alt in (first, second):
        resp = await async_client.post(f"{BASE}/claim/HOST1234", headers=_auth(alt))
        assert resp.status_code == 200, resp.text

    assert resp.json()["gems_awarded"] == 0
    assert await _gems(db_session, referrer.id) == 50
    assert await _gems(db_session, first.id) == 50
    assert await _gems(db_session, second.id) is None


@pytest.mark.asyncio
async def test_an_inbox_welcomed_by_one_referrer_is_not_paid_by_another(
    async_client, db_session
):
    one = await _user(db_session, "hostA", code="HOSTA123")
    other = await _user(db_session, "hostB", code="HOSTB123")
    first = await _user(db_session, "farm1", email="Farm.Er+1@gmail.com")
    second = await _user(db_session, "farm2", email="farmer+2@googlemail.com")

    assert (await async_client.post(f"{BASE}/claim/HOSTA123", headers=_auth(first))).status_code == 200
    resp = await async_client.post(f"{BASE}/claim/HOSTB123", headers=_auth(second))

    assert resp.status_code == 200, resp.text
    assert resp.json()["gems_awarded"] == 0
    assert await _gems(db_session, second.id) is None
    assert await _gems(db_session, other.id) is None
    assert await _gems(db_session, one.id) == 50
    db_session.expire_all()
    recorded = (
        await db_session.execute(select(User.referred_by).where(User.id == second.id))
    ).scalar_one()
    assert recorded == other.id


@pytest.mark.asyncio
async def test_dots_still_tell_apart_non_gmail_inboxes(async_client, db_session):
    referrer = await _user(db_session, "host2", code="HOST5678", email="ab@example.org")
    first = await _user(db_session, "dot1", email="a.b@example.org")
    second = await _user(db_session, "dot2", email="a.b.c@example.org")

    for alt in (first, second):
        resp = await async_client.post(f"{BASE}/claim/HOST5678", headers=_auth(alt))
        assert resp.status_code == 200, resp.text

    assert await _gems(db_session, referrer.id) == 100


@pytest.mark.asyncio
async def test_an_address_with_no_inbox_name_is_compared_as_typed(async_client, db_session):
    host = await _user(db_session, "plushost", code="PLUS1234", email="+host@gmail.com")
    first = await _user(db_session, "plus1", email="+one@gmail.com")
    second = await _user(db_session, "plus2", email="+two@gmail.com")
    # Not folded into "@gmail.com" with the others, nor into "host@gmail.com".
    third = await _user(db_session, "plus3", email="host@gmail.com")

    for alt in (first, second, third):
        resp = await async_client.post(f"{BASE}/claim/PLUS1234", headers=_auth(alt))
        assert resp.status_code == 200, resp.text
        assert resp.json()["gems_awarded"] == 50

    assert await _gems(db_session, host.id) == 150


@pytest.mark.asyncio
async def test_one_inbox_claiming_two_referrers_at_once_is_paid_once(db_session, db_engine):
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.routes.referral import claim_referral_code

    hosts = [
        await _user(db_session, "racehostA", code="RACEA123"),
        await _user(db_session, "racehostB", code="RACEB123"),
    ]
    twins = [
        await _user(db_session, "racetwin1", email="race.twin+1@gmail.com"),
        await _user(db_session, "racetwin2", email="racetwin+2@googlemail.com"),
    ]
    sessions = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def claim(code, twin):
        async with sessions() as db:
            return await claim_referral_code(code=code, current_user=twin, db=db)

    results = await asyncio.gather(
        claim("RACEA123", twins[0]), claim("RACEB123", twins[1])
    )

    assert sorted(r.gems_awarded for r in results) == [0, 50]
    paid_hosts = [await _gems(db_session, h.id) for h in hosts]
    assert sorted(g or 0 for g in paid_hosts) == [0, 50]
