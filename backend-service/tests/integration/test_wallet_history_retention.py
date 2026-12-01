"""Gem history pages through every row and forgets rows older than a year.

The wallet screen shows ten rows and "See all" pages through the rest, so
paging must neither repeat nor skip a row. The yearly prune must leave the
balance and lifetime totals alone: they live on the wallet, not in the history.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.gamification import UserWallet, WalletTransaction
from app.services.wallet_retention_service import prune_wallet_transactions


async def _ledger(db: AsyncSession, user_id, ages_in_days: list[int]) -> None:
    for i, _ in enumerate(ages_in_days):
        await WalletCRUD.add_gems(db, user_id, 5, "daily_streak_reward", f"day {i}")
    rows = (
        await db.scalars(
            select(WalletTransaction)
            .where(WalletTransaction.user_id == user_id)
            .order_by(WalletTransaction.description)
        )
    ).all()
    now = datetime.now(UTC)
    for row, age in zip(rows, ages_in_days):
        row.created_at = now - timedelta(days=age)
    await db.commit()


@pytest.mark.asyncio
async def test_pages_cover_every_row_once(
    async_client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_user
):
    await _ledger(db_session, test_user.id, list(range(25)))

    seen: list[str] = []
    for offset in (0, 10, 20, 30):
        response = await async_client.get(
            f"/api/v1/gamification/wallet/history?limit=10&offset={offset}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        seen += [row["id"] for row in response.json()["data"]]

    assert len(seen) == 25
    assert len(set(seen)) == 25


@pytest.mark.asyncio
async def test_prune_drops_only_old_rows_and_keeps_the_balance(
    db_session: AsyncSession, test_user
):
    await _ledger(db_session, test_user.id, [1, 200, 364, 366, 800])
    wallet = await db_session.scalar(
        select(UserWallet).where(UserWallet.user_id == test_user.id)
    )
    before = (wallet.gems, wallet.total_gems_earned)

    result = await prune_wallet_transactions(db_session, batch_size=1)

    assert result.deleted == 2
    remaining = (
        await db_session.scalars(
            select(WalletTransaction.created_at).where(
                WalletTransaction.user_id == test_user.id
            )
        )
    ).all()
    assert len(remaining) == 3
    await db_session.refresh(wallet)
    assert (wallet.gems, wallet.total_gems_earned) == before == (25, 25)
