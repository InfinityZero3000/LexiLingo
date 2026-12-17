#!/usr/bin/env python3
"""Create labelled perf-test users (any database) and write a 600-mode token file.

Users are `perf-load-<hex>@loadtest.example.com` (a reserved-name TLD such as .invalid fails the
response e-mail validation, so /users/me would 500), and `--cleanup` removes exactly them,
also the older `@loadtest.invalid` ones.
Refuses a database without `_test` unless --allow-production is given.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import AsyncSessionLocal  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.models.user import User  # noqa: E402

DOMAIN = "@loadtest.example.com"
LEGACY_DOMAINS = ("@loadtest.invalid",)


async def _seed(ids: list[uuid.UUID]) -> None:
    rows = [
        {
            "id": i,
            "email": f"perf-load-{i.hex}{DOMAIN}",
            "username": f"perf_load_{i.hex}",
            "hashed_password": "!load-login-disabled!",
            "display_name": "perf load user",
            "is_active": True,
            "is_verified": True,
            "native_language": "vi",
            "target_language": "en",
            "level": "A2",
        }
        for i in ids
    ]
    async with AsyncSessionLocal() as s:
        await s.execute(insert(User).values(rows).on_conflict_do_nothing(index_elements=["id"]))
        await s.commit()


async def _cleanup() -> int:
    async with AsyncSessionLocal() as s:
        pattern = or_(*(User.email.like(f"perf-load-%{d}") for d in (DOMAIN, *LEGACY_DOMAINS)))
        r = await s.execute(delete(User).where(pattern))
        await s.commit()
        return r.rowcount


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--output", type=Path)
    p.add_argument("--hours", type=int, default=3)
    p.add_argument("--cleanup", action="store_true")
    p.add_argument("--allow-production", action="store_true")
    a = p.parse_args()
    name = make_url(os.environ["DATABASE_URL"]).database or ""
    if not name.endswith("_test") and not a.allow_production:
        raise RuntimeError("non-test database: pass --allow-production")
    if a.cleanup:
        print(f"deleted {asyncio.run(_cleanup())} perf users")
        return 0
    if not a.output or not 1 <= a.count <= 1000:
        raise ValueError("--output and 1<=count<=1000 required")
    ids = [uuid.uuid4() for _ in range(a.count)]
    asyncio.run(_seed(ids))
    fd = os.open(a.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        for i in ids:
            tok = create_access_token({"sub": str(i), "role": "user"}, timedelta(hours=a.hours))
            f.write(json.dumps({"user_id": str(i), "token": tok}) + "\n")
    print(f"seeded {a.count} perf users")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
