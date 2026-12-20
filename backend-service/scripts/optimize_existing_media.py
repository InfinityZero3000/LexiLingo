"""
Recompress images uploaded before upload-time optimisation existed
===================================================================
Covers, badges, banners, shop icons and avatars were stored as uploaded (up to
2 MB). `app.services.image_optimizer` now shrinks new uploads; this does the same
for the files already in /app/data/media.

Safe by construction:
  * report only unless --write;
  * the optimised copy is written NEXT TO the original under a new name, so a
    cached or hand-copied old URL keeps working and nothing is deleted;
  * database URLs are switched to the new name in one transaction, after every
    file has been written; a file whose optimised copy is not smaller is skipped.

Run (take a backup first: scripts/backup-prod.sh):
    cd backend-service
    venv/bin/python3 -m scripts.optimize_existing_media                    # report
    venv/bin/python3 -m scripts.optimize_existing_media --write            # write + repoint
    venv/bin/python3 -m scripts.optimize_existing_media --media-dir /app/data/media --min-kb 150
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.services.image_optimizer import optimize_image

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

URL_COLUMNS = (
    ("courses", "thumbnail_url"),
    ("units", "icon_url"),
    ("achievements", "badge_icon"),
    ("shop_items", "icon_url"),
    ("banners", "image_url"),
    ("users", "avatar_url"),
)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--media-dir", default="/app/data/media")
    parser.add_argument("--min-kb", type=int, default=150)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    media_dir = Path(args.media_dir)
    if not media_dir.is_dir():
        sys.exit(f"{media_dir} is not a directory")

    candidates = []
    for path in sorted(media_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS and path.stat().st_size >= args.min_kb * 1024:
            original = path.read_bytes()
            data, ext = optimize_image(original, path.suffix.lower())
            if len(data) < len(original) * 0.9:
                candidates.append((path, data, ext, len(original)))

    saved = sum(old - len(data) for _, data, _, old in candidates)
    print(f"{len(candidates)} images would shrink, {saved / 1024 / 1024:.1f} MB saved")
    for path, data, _, old in candidates[:40]:
        print(f"  {path.relative_to(media_dir)}: {old // 1024} KB -> {len(data) // 1024} KB")
    if not args.write or not candidates:
        print("report only; pass --write to apply")
        return

    renames: list[tuple[str, str]] = []
    for path, data, ext, _ in candidates:
        new_name = f"{uuid.uuid4().hex}{ext}"
        (path.parent / new_name).write_bytes(data)
        rel = path.relative_to(media_dir).as_posix()
        renames.append((f"/media/{rel}", f"/media/{path.parent.relative_to(media_dir).as_posix()}/{new_name}".replace("/./", "/")))

    async with AsyncSessionLocal() as db:
        changed = 0
        for old, new in renames:
            for table, column in URL_COLUMNS:
                result = await db.execute(
                    text(f"UPDATE {table} SET {column} = REPLACE({column}, :old, :new) WHERE {column} LIKE :like"),
                    {"old": old, "new": new, "like": f"%{old}"},
                )
                changed += result.rowcount or 0
        await db.commit()
    print(f"wrote {len(renames)} files, repointed {changed} rows; originals left in place")


if __name__ == "__main__":
    asyncio.run(main())
