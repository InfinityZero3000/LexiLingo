"""Shrink admin-uploaded images before they are stored and served to learners."""

from __future__ import annotations

import io
import logging

logger = logging.getLogger(__name__)

MAX_IMAGE_SIDE = 1280
SKIP_BELOW_BYTES = 60 * 1024
WEBP_QUALITY = 82
MAX_PIXELS = 40_000_000


def optimize_image(contents: bytes, extension: str) -> tuple[bytes, str]:
    """Return (bytes, extension) re-encoded as WebP within MAX_IMAGE_SIDE.

    The original is returned untouched when it cannot be decoded, is already
    small, or the result would not be smaller.
    """
    try:
        from PIL import Image
    except ImportError:
        return contents, extension

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(contents)) as img:
            img.load()
            width, height = img.size
            if len(contents) <= SKIP_BELOW_BYTES and max(width, height) <= MAX_IMAGE_SIDE:
                return contents, extension
            work = img
            if max(width, height) > MAX_IMAGE_SIDE:
                work = img.copy()
                work.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
            if work.mode not in ("RGB", "RGBA"):
                work = work.convert("RGBA" if "transparency" in work.info or work.mode in ("LA", "PA") else "RGB")
            out = io.BytesIO()
            work.save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
    except Exception as exc:
        logger.info("image not optimised, stored as uploaded: %s", exc)
        return contents, extension

    optimised = out.getvalue()
    if len(optimised) >= len(contents) and extension == ".webp":
        return contents, extension
    return optimised, ".webp"
