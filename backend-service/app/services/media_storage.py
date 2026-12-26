"""The one place that writes and deletes uploaded media. Files are on disk today; a second server means changing only this."""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

import anyio

from app.core.media_paths import MEDIA_DIR

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
AVATARS = "avatars"


def media_target(folder: str) -> tuple[Path, str]:
    """The media volume in the container, the static folder on a developer's machine."""
    if MEDIA_DIR.is_dir():
        return MEDIA_DIR / folder, f"/media/{folder}"
    return STATIC_DIR / folder, f"/static/{folder}"


def _write(folder: str, name: str, contents: bytes) -> str:
    target, url_prefix = media_target(folder)
    target.mkdir(parents=True, exist_ok=True)
    # Renamed into place: names are cached for a year, so a half-written file must never be served.
    partial = target / f".{name}.part"
    try:
        partial.write_bytes(contents)
        os.replace(partial, target / name)
    finally:
        partial.unlink(missing_ok=True)
    return f"{url_prefix}/{name}"


async def save_media(folder: str, name: str, contents: bytes) -> str:
    """Store a file under a name that is never reused; returns its URL path."""
    return await anyio.to_thread.run_sync(_write, folder, name, contents)


def _delete_avatars(user_id: uuid.UUID, keep: str | None) -> int:
    target, _ = media_target(AVATARS)
    old = [path for path in target.glob(f"{user_id}-*") if path.name != keep]
    for path in old:
        path.unlink(missing_ok=True)
    return len(old)


async def save_avatar(user_id: uuid.UUID, extension: str, contents: bytes) -> str:
    """Store a learner's avatar and drop the previous ones."""
    name = f"{user_id}-{uuid.uuid4().hex[:12]}{extension}"
    url = await save_media(AVATARS, name, contents)
    await anyio.to_thread.run_sync(_delete_avatars, user_id, name)
    return url


async def delete_avatars(user_id: uuid.UUID) -> None:
    """After an account is deleted. The account is already gone, so a disk error is logged, not raised."""
    try:
        await anyio.to_thread.run_sync(_delete_avatars, user_id, None)
    except OSError as exc:
        logger.error("Could not delete the avatar files of a deleted account: %s", type(exc).__name__)
