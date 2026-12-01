"""Retention for the gem ledger.

``wallet_transactions`` is a per-event history shown to the learner. The
balance and lifetime totals live on ``user_wallets`` (``gems``,
``total_gems_earned``, ``total_gems_spent``), so dropping old history rows
changes no number a learner or the shop relies on. The only reader that looks
back is the referral cap, and it reads today's rows only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gamification import WalletTransaction

WALLET_HISTORY_RETENTION_DAYS = 365

# Same batching as prune_exercise_attempts: short statements on a 2-vCPU box.
PRUNE_BATCH_SIZE = 5000


@dataclass(frozen=True, slots=True)
class WalletPruneResult:
    deleted: int
    cutoff: datetime


async def prune_wallet_transactions(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    retention_days: int = WALLET_HISTORY_RETENTION_DAYS,
    batch_size: int = PRUNE_BATCH_SIZE,
) -> WalletPruneResult:
    """Delete wallet history rows older than the retention window."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    deleted = 0
    while True:
        ids = (
            await session.scalars(
                select(WalletTransaction.id)
                .where(WalletTransaction.created_at < cutoff)
                .limit(batch_size)
            )
        ).all()
        if not ids:
            break
        result = await session.execute(
            delete(WalletTransaction)
            .where(WalletTransaction.id.in_(ids))
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        deleted += result.rowcount or 0
    return WalletPruneResult(deleted=deleted, cutoff=cutoff)
