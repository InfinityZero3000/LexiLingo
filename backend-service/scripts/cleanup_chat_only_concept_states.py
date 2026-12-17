"""
Remove concept states that only chat ever moved
================================================
Chat no longer feeds mastery or the FSRS schedule (CHAT_SOURCE in
app/services/learner_state.py). Rows written before that change by chat alone
still carry a mastery and a review date nobody earned.

A row is "chat-only" when it has applied chat events, no event from any other
source, and its attempt_count equals the number of those chat events. Anything
else that chat touched is "mixed" and is left as is: practice also moved it, so
the numbers cannot be split apart without a replay, and no replay is done here.

Run:
    cd backend-service
    venv/bin/python3 -m scripts.cleanup_chat_only_concept_states            # report only
    venv/bin/python3 -m scripts.cleanup_chat_only_concept_states --write --i-understand

--write deletes production learner data: it needs the owner's confirmation first.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import LearnerConceptState, LearnerObservationEvent
from app.services.learner_state import CHAT_SOURCE, bump_learner_state_epoch


@dataclass(frozen=True, slots=True)
class CleanupPlan:
    chat_only: list[tuple[UUID, UUID, str, int]]
    mixed: list[tuple[UUID, UUID, str, int, int, int]]


async def plan_cleanup(session: AsyncSession) -> CleanupPlan:
    is_chat = LearnerObservationEvent.source == CHAT_SOURCE
    chat_count = func.coalesce(func.sum(case((is_chat, 1), else_=0)), 0)
    other_count = func.coalesce(func.sum(case((is_chat, 0), else_=1)), 0)
    rows = (
        await session.execute(
            select(
                LearnerConceptState.id,
                LearnerConceptState.user_id,
                LearnerConceptState.concept_id,
                LearnerConceptState.attempt_count,
                chat_count,
                other_count,
            )
            .select_from(LearnerConceptState)
            .outerjoin(
                LearnerObservationEvent,
                (LearnerObservationEvent.user_id == LearnerConceptState.user_id)
                & (LearnerObservationEvent.concept_id == LearnerConceptState.concept_id)
                & (LearnerObservationEvent.status == "applied"),
            )
            .group_by(LearnerConceptState.id)
            .having(chat_count > 0)
        )
    ).all()
    chat_only: list[tuple[UUID, UUID, str, int]] = []
    mixed: list[tuple[UUID, UUID, str, int, int, int]] = []
    for state_id, user_id, concept_id, attempts, chat, other in rows:
        if other == 0 and int(attempts) == int(chat):
            chat_only.append((state_id, user_id, concept_id, int(chat)))
        else:
            mixed.append((state_id, user_id, concept_id, int(attempts), int(chat), int(other)))
    return CleanupPlan(chat_only=chat_only, mixed=mixed)


async def delete_chat_only(session: AsyncSession, plan: CleanupPlan) -> int:
    ids = [row[0] for row in plan.chat_only]
    if not ids:
        return 0
    result = await session.execute(
        delete(LearnerConceptState).where(LearnerConceptState.id.in_(ids))
    )
    # Recommendations and TraceCAG artifacts are keyed on the epoch, not on the rows.
    now = datetime.now(UTC)
    for user_id in sorted({row[1] for row in plan.chat_only}):
        await bump_learner_state_epoch(session, user_id, now)
    return int(result.rowcount or 0)


def _print_plan(plan: CleanupPlan) -> None:
    print(f"chat-only rows (would be deleted): {len(plan.chat_only)}")
    for _, user_id, concept_id, chat in plan.chat_only:
        print(f"  {user_id} {concept_id} chat_events={chat}")
    print(f"mixed, left as is: {len(plan.mixed)}")
    for _, user_id, concept_id, attempts, chat, other in plan.mixed:
        print(
            f"  {user_id} {concept_id} attempts={attempts} chat_events={chat} other_events={other}"
        )


async def main(write: bool) -> None:
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        plan = await plan_cleanup(session)
        _print_plan(plan)
        if not write:
            print("dry run: nothing deleted")
            return
        deleted = await delete_chat_only(session, plan)
        await session.commit()
        print(f"deleted {deleted} rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true", help="delete the chat-only rows")
    parser.add_argument(
        "--i-understand",
        action="store_true",
        help="confirm the owner approved this production data change",
    )
    args = parser.parse_args()
    if args.write and not args.i_understand:
        print(
            "--write deletes production learner data and needs the owner's confirmation; "
            "re-run with --write --i-understand once it is given."
        )
        sys.exit(2)
    asyncio.run(main(args.write))
