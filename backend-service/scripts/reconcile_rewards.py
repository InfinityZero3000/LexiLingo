"""Audit/backfill historical reward accounting, dry-run by default.

From backend-service: python -m scripts.reconcile_rewards --user-id UUID
Apply requires --report-file PATH: a prepared before/after report is fsynced
before committing each user, then a commit receipt is appended. Reports survive
stdout failure. Undo with --undo-report PATH (dry-run unless --apply); changed
accounts/rows cause refusal. Account XP is never reset or incremented.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.user import User
from app.services.reward_reconciliation import reconcile_rewards, undo_reward_reconciliation
from app.services.xp_service import invalidate_reward_caches


def persist_report(path, report):
    if path:
        # Append a durable preparation record before database commit. A failed
        # commit may leave a prepared-only record; guarded undo verifies the DB
        # and refuses it if the proposed changes never became durable.
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(report, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


def show_report(report):
    try:
        print(json.dumps(report, sort_keys=True), flush=True)
    except BrokenPipeError:
        # Apply always has a separate durable report, so closing a pipe cannot
        # lose recovery information or stop a batch between its two receipts.
        pass


async def finish(db, args, report):
    report["operation_id"] = str(uuid4())
    report["status"] = "prepared" if args.apply else "dry_run"
    persist_report(args.report_file, report)
    if args.apply:
        await db.commit()
        receipt = {
            "operation_id": report["operation_id"],
            "status": "committed",
            "action": report["action"],
            "user_id": report["user_id"],
        }
        persist_report(args.report_file, receipt)
        await invalidate_reward_caches(report["user_id"])
        report["status"] = "committed"
    else:
        await db.rollback()
    show_report(report)


async def run(args):
    if args.undo_report:
        records = [
            json.loads(line)
            for line in Path(args.undo_report).read_text().splitlines()
            if line.strip()
        ]
        reports = [
            row
            for row in records
            if row.get("action") == "reconcile" and row.get("apply") and "ledger_backfills" in row
        ]
        for report in reversed(reports):
            async with AsyncSessionLocal() as db:
                result = await undo_reward_reconciliation(db, report, apply=args.apply)
                await finish(db, args, result)
        return
    cursor = None
    processed = 0
    while processed < args.limit:
        async with AsyncSessionLocal() as db:
            query = (
                select(User.id)
                .order_by(User.id)
                .limit(min(args.batch_size, args.limit - processed))
            )
            if args.user_id:
                query = query.where(User.id == args.user_id)
            elif cursor:
                query = query.where(User.id > cursor)
            user_ids = list((await db.scalars(query)).all())
        if not user_ids:
            break
        for user_id in user_ids:
            async with AsyncSessionLocal() as db:
                report = await reconcile_rewards(db, user_id, apply=args.apply)
                await finish(db, args, report)
            processed += 1
        cursor = user_ids[-1]
        if args.user_id:
            break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=UUID)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--report-file", type=Path)
    parser.add_argument("--undo-report", type=Path)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    if args.batch_size < 1 or args.limit < 1:
        parser.error("batch-size and limit must be positive")
    if args.apply and not args.report_file:
        parser.error("--apply requires --report-file for durable before/after recovery records")
    if args.undo_report and args.user_id:
        parser.error("--undo-report cannot be combined with --user-id")
    asyncio.run(run(args))
