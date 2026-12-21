"""Exit 1 when the database at DATABASE_URL lacks something the models declare."""

import asyncio
import sys

import app.models  # noqa: F401  registers every table
from app.core.database import engine
from app.services.schema_drift import check_schema_drift


async def main() -> int:
    report = await check_schema_drift(engine)
    await engine.dispose()
    for issue in report["issues"]:
        print(f"{issue['kind']}: {issue['table'] or ''} {issue['detail']}")
    print(f"schema drift: {report['issue_count']} issue(s)")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
