"""Admin requests that move gems or items are applied once per idempotency key."""
import hashlib
import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import Header, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.refusal import refusal
from app.models.app_setting import AdminRequestReceipt
from app.models.user import User

# Optional: clients released before it send nothing and keep their old behaviour.
IdempotencyKey = Annotated[
    str | None, Header(alias="X-Idempotency-Key", min_length=8, max_length=100)
]


async def lock_users(db: AsyncSession, *user_ids: UUID) -> None:
    """In the order given: the learner, then the admin, as a referral claim locks them.
    NO KEY UPDATE, so audit and ledger rows that only reference a user do not wait
    for (or deadlock with) this lock."""
    for user_id in user_ids:
        await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def _hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


async def replayed_response(
    db: AsyncSession, actor_id: UUID, operation: str, key: str | None, payload: dict[str, Any]
) -> dict[str, Any] | None:
    """The stored answer if this request was already applied. Call after `lock_users`
    on the actor: that lock is what makes a simultaneous resend wait for the first."""
    if key is None:
        return None
    receipt = (
        await db.execute(
            select(AdminRequestReceipt).where(
                AdminRequestReceipt.actor_id == actor_id,
                AdminRequestReceipt.operation == operation,
                AdminRequestReceipt.request_key == key,
            )
        )
    ).scalar_one_or_none()
    if receipt is None:
        return None
    if receipt.payload_hash != _hash(payload):
        raise refusal(
            status.HTTP_409_CONFLICT,
            "This request key was already used for a different request.",
            {"reason": "idempotency_key_reused"},
        )
    return receipt.response


def queue_receipt(
    db: AsyncSession,
    actor_id: UUID,
    operation: str,
    key: str | None,
    payload: dict[str, Any],
    response: dict[str, Any],
) -> None:
    """Queue the answer in the transaction that applies the request. Caller commits."""
    if key is not None:
        db.add(
            AdminRequestReceipt(
                actor_id=actor_id,
                operation=operation,
                request_key=key,
                payload_hash=_hash(payload),
                response=response,
            )
        )
