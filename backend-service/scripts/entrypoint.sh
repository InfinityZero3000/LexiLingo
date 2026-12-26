#!/usr/bin/env bash
# Production entrypoint — handles fresh DB init + incremental migrations.
#
# Logic:
#   First deployment   → create_tables.py (create_all) + alembic stamp head
#   Re-deployment      → alembic upgrade head (incremental)
#   DB newer than image → skip migrations, start API (this is a rollback)
#   DB unreachable     → skip migration step, start API so Render can bind port
#
# MIGRATE_MODE:
#   auto (default)  migrate, then serve
#   only            migrate and exit; an unreachable database is an error here
#   off             serve; another container owns the migration
#
# Usage:
#   ./scripts/entrypoint.sh            (production)
#   DATABASE_URL=postgresql+asyncpg://... ./scripts/entrypoint.sh

set -euo pipefail

echo "=== LexiLingo Backend Startup ==="
if [ -n "${DATABASE_URL:-}" ]; then
    echo "DATABASE_URL: <configured>"
else
    echo "DATABASE_URL: <not set>"
fi

MIGRATE_MODE="${MIGRATE_MODE:-auto}"
case "$MIGRATE_MODE" in
    auto|only|off) ;;
    *) echo ">>> ERROR: MIGRATE_MODE must be auto, only or off"; exit 1 ;;
esac

if [ "$MIGRATE_MODE" = off ]; then
    DB_STATE=off
else
# Check whether alembic_version table exists (means DB was previously managed by Alembic).
DB_STATE=$(python - <<'EOF'
import asyncio, sys, os
from app.core.config import settings
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

url = settings.async_database_url
if not url or url.startswith("sqlite"):
    print("skip")
    sys.exit(0)


def unknown_to_this_image(revisions: list[str]) -> bool:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    known = {r.revision for r in ScriptDirectory.from_config(Config("alembic.ini")).walk_revisions()}
    return any(revision not in known for revision in revisions)


async def check() -> str:
    engine = create_async_engine(url, pool_size=1, max_overflow=0)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'alembic_version'"
            ))
            if not result.scalar():
                return "fresh"
            rows = await conn.execute(text("SELECT version_num FROM alembic_version"))
            revisions = list(rows.scalars())
    except Exception as e:
        print(f"DB check failed ({type(e).__name__})", file=sys.stderr)
        return "unreachable"
    finally:
        await engine.dispose()
    return "ahead" if unknown_to_this_image(revisions) else "existing"

print(str(asyncio.run(check())))
EOF
)
fi

case "$DB_STATE" in
    fresh)
        echo ">>> Fresh database detected — running create_all + alembic stamp head..."
        python scripts/create_tables.py
        alembic stamp head
        echo ">>> Schema initialised."
        ;;
    existing)
        echo ">>> Existing database — applying pending Alembic migrations..."
        alembic upgrade head
        echo ">>> Migrations applied."
        ;;
    ahead)
        # A rolled-back image cannot locate the newer revision, so `alembic upgrade` would exit and the
        # container would restart forever. Migrations are expand-only: the older code runs on this schema.
        echo ">>> WARNING: Database schema is newer than this image (rollback). Skipping migrations."
        ;;
    off)
        echo ">>> MIGRATE_MODE=off — serving without touching the schema."
        ;;
    unreachable)
        if [ "$MIGRATE_MODE" = only ]; then
            echo ">>> ERROR: Database unreachable; nothing was migrated."
            exit 1
        fi
        echo ">>> WARNING: Database unreachable during startup probe. Skipping migrations and continuing to bind API port."
        echo ">>> WARNING: Check DATABASE_URL / network access on Render. Readiness checks may fail until DB is reachable."
        ;;
    skip)
        echo ">>> No production PostgreSQL database configured — skipping migration bootstrap."
        ;;
    *)
        echo ">>> ERROR: Unexpected database probe result: $DB_STATE"
        exit 1
        ;;
esac

if [ "$MIGRATE_MODE" = only ]; then
    echo ">>> Migration step finished."
    exit 0
fi

# nginx keeps idle upstream connections for 60 s; uvicorn must outlive that or it closes one just as nginx
# reuses it ("recv() failed (104: Connection reset by peer)" -> a 502 on a POST). Default is 5 s.
echo ">>> Starting Uvicorn..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${UVICORN_WORKERS:-1}" \
    --timeout-keep-alive 75 \
    --proxy-headers \
    --no-access-log \
    --forwarded-allow-ips="*"
