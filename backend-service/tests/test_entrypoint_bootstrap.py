import asyncio
import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "scripts" / "entrypoint.sh"


def _write_executable(path: Path, source: str) -> None:
    path.write_text(source)
    path.chmod(0o755)


def test_fresh_database_bootstrap_uses_create_tables_and_redacts_database_url(
    tmp_path,
):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_executable(
        fake_bin / "python",
        """#!/usr/bin/env bash
if [ "${1:-}" = "-" ]; then
  cat >/dev/null
  echo fresh
else
  printf 'python %s\n' "$*" >> "$COMMAND_LOG"
fi
""",
    )
    _write_executable(
        fake_bin / "alembic",
        """#!/usr/bin/env bash
printf 'alembic %s\n' "$*" >> "$COMMAND_LOG"
""",
    )
    _write_executable(
        fake_bin / "uvicorn",
        """#!/usr/bin/env bash
printf 'uvicorn %s\n' "$*" >> "$COMMAND_LOG"
""",
    )
    secret_url = "postgresql+asyncpg://private-user:super-secret@db.internal/app"
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "COMMAND_LOG": str(command_log),
        "DATABASE_URL": secret_url,
    }

    result = subprocess.run(
        ["bash", str(ENTRYPOINT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    output = result.stdout + result.stderr
    commands = command_log.read_text().splitlines()
    assert secret_url not in output
    assert "private-user" not in output
    assert "super-secret" not in output
    assert "DATABASE_URL: <configured>" in output
    assert commands[:2] == [
        "python scripts/create_tables.py",
        "alembic stamp head",
    ]
    assert commands[2].startswith("uvicorn app.main:app")
    assert (ROOT / "scripts" / "create_tables.py").is_file()


def test_unreachable_probe_redacts_secret_exception_and_still_starts_api(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_executable(
        fake_bin / "python",
        """#!/usr/bin/env bash
if [ "${1:-}" = "-" ]; then
  cat >/dev/null
  echo 'DB check error: InvalidPasswordError' >&2
  echo unreachable
fi
""",
    )
    _write_executable(
        fake_bin / "uvicorn",
        """#!/usr/bin/env bash
printf 'uvicorn %s\n' "$*" >> "$COMMAND_LOG"
""",
    )
    secret_url = (
        "postgresql+asyncpg://secret-user:secret-password@db.internal/app_test"
    )
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "COMMAND_LOG": str(command_log),
        "DATABASE_URL": secret_url,
    }

    result = subprocess.run(
        ["bash", str(ENTRYPOINT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    output = result.stdout + result.stderr
    assert "DB check error: InvalidPasswordError" in output
    assert "Database unreachable during startup probe" in output
    assert secret_url not in output
    assert "secret-user" not in output
    assert "secret-password" not in output
    assert command_log.read_text().startswith("uvicorn app.main:app")


def test_probe_source_logs_exception_type_not_exception_message():
    source = ENTRYPOINT.read_text()

    assert 'type(e).__name__' in source
    assert 'f"DB check error: {e}"' not in source


@pytest.mark.parametrize(
    ("revision", "migrates"),
    [("admin_request_receipts", True), ("from_a_newer_release", False)],
)
async def test_an_older_image_starts_on_a_newer_schema(tmp_path, revision, migrates):
    """A rollback puts back an image that does not know the database's revision."""
    url = make_url(TEST_DATABASE_URL)
    name = url.database.removesuffix("_test") + "_entrypoint_test"
    database_url = url.set(database=name).render_as_string(hide_password=False)
    dsn = url.set(drivername="postgresql")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    for command in ("alembic", "uvicorn"):
        _write_executable(
            fake_bin / command,
            f"#!/usr/bin/env bash\nprintf '{command} %s\\n' \"$*\" >> \"$COMMAND_LOG\"\n",
        )
    # A wrapper, not a symlink: a venv's python finds its packages from its own path.
    _write_executable(fake_bin / "python", f'#!/usr/bin/env bash\nexec "{sys.executable}" "$@"\n')

    admin = await asyncpg.connect(dsn.set(database="postgres").render_as_string(hide_password=False))
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{name}"')
        conn = await asyncpg.connect(dsn.set(database=name).render_as_string(hide_password=False))
        await conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)")
        await conn.execute("INSERT INTO alembic_version VALUES ($1)", revision)
        await conn.close()
        result = await asyncio.to_thread(
            subprocess.run,
            ["bash", str(ENTRYPOINT)],
            cwd=ROOT,
            env={
                **os.environ,
                "PATH": f"{fake_bin}:{os.environ['PATH']}",
                "PYTHONPATH": str(ROOT),
                "COMMAND_LOG": str(command_log),
                "DATABASE_URL": database_url,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()

    assert result.returncode == 0, result.stdout + result.stderr
    commands = command_log.read_text().splitlines()
    assert ("alembic upgrade head" in commands) is migrates
    assert commands[-1].startswith("uvicorn app.main:app")


@pytest.mark.parametrize(
    ("mode", "state", "code", "expected"),
    [
        ("only", "existing", 0, ["alembic upgrade head"]),
        ("only", "ahead", 0, []),
        ("only", "unreachable", 1, []),
        ("off", "existing", 0, ["uvicorn"]),
        ("auto", "existing", 0, ["alembic upgrade head", "uvicorn"]),
        ("sometimes", "existing", 1, []),
    ],
)
def test_migrate_mode_separates_migrating_from_serving(tmp_path, mode, state, code, expected):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    command_log.touch()
    _write_executable(fake_bin / "python", f"#!/usr/bin/env bash\ncat >/dev/null\necho {state}\n")
    _write_executable(fake_bin / "alembic", '#!/usr/bin/env bash\necho "alembic $*" >> "$COMMAND_LOG"\n')
    _write_executable(fake_bin / "uvicorn", '#!/usr/bin/env bash\necho uvicorn >> "$COMMAND_LOG"\n')

    result = subprocess.run(
        ["bash", str(ENTRYPOINT)],
        env={
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "COMMAND_LOG": str(command_log),
            "MIGRATE_MODE": mode,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == code, result.stdout + result.stderr
    assert command_log.read_text().splitlines() == expected
