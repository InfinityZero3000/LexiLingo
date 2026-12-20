import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.services.image_optimizer import MAX_IMAGE_SIDE, optimize_image


def _png(size: tuple[int, int], noisy: bool = True) -> bytes:
    img = Image.effect_noise(size, 80).convert("RGB") if noisy else Image.new("RGB", size, "white")
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_large_upload_is_shrunk_to_webp():
    original = _png((2400, 1600))
    data, ext = optimize_image(original, ".png")
    assert ext == ".webp"
    assert len(data) < len(original)
    with Image.open(io.BytesIO(data)) as out:
        assert max(out.size) == MAX_IMAGE_SIDE


def test_small_image_is_left_alone():
    original = _png((64, 64), noisy=False)
    assert optimize_image(original, ".png") == (original, ".png")


def test_undecodable_bytes_are_kept_as_uploaded():
    fake = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    assert optimize_image(fake, ".png") == (fake, ".png")


def test_transparency_survives():
    img = Image.new("RGBA", (1600, 1600), (255, 0, 0, 0))
    out = io.BytesIO()
    img.save(out, format="PNG")
    data, ext = optimize_image(out.getvalue() + b"", ".png")
    with Image.open(io.BytesIO(data)) as result:
        assert "A" in result.mode


@pytest.mark.asyncio
async def test_media_cache_headers(tmp_path):
    from app.main import _MediaFiles
    from fastapi import FastAPI

    (tmp_path / ("a" * 32 + ".webp")).write_bytes(b"x")
    (tmp_path / "hello.mp3").write_bytes(b"x")
    app = FastAPI()
    app.mount("/media", _MediaFiles(directory=tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        hashed = await c.get("/media/" + "a" * 32 + ".webp")
        named = await c.get("/media/hello.mp3")
    assert hashed.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert named.headers["cache-control"] == "public, max-age=3600"
