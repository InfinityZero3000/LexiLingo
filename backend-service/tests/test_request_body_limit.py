import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app, request_body_limit
from app.routes.admin_ielts import _MAX_AUDIO_BYTES, MAX_AUDIO_REQUEST_BYTES

PREFIX = settings.API_V1_PREFIX
UPLOAD = f"{PREFIX}/admin/ielts/upload-audio"
TWELVE_MB = 12 * 1024 * 1024


def test_ielts_audio_upload_may_exceed_the_app_wide_cap():
    # The route accepts 20 MB recordings; the 10 MB app-wide cap answered 413 first.
    assert request_body_limit(UPLOAD) > _MAX_AUDIO_BYTES
    assert request_body_limit(UPLOAD) == MAX_AUDIO_REQUEST_BYTES


def test_every_other_route_keeps_its_cap():
    assert request_body_limit(f"{PREFIX}/admin/courses") == settings.MAX_REQUEST_BODY_BYTES
    assert request_body_limit(f"{UPLOAD}/extra") == settings.MAX_REQUEST_BODY_BYTES
    assert (
        request_body_limit(f"{PREFIX}/internal/learner-state/observations")
        == settings.LEARNER_STATE_MAX_BODY_BYTES
    )


@pytest.mark.asyncio
async def test_middleware_lets_a_12mb_audio_body_reach_the_route():
    headers = {"content-length": str(TWELVE_MB), "content-type": "multipart/form-data; boundary=x"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        upload = await client.post(UPLOAD, headers=headers, content=b"")
        other = await client.post(f"{PREFIX}/admin/courses", headers=headers, content=b"")
    assert other.status_code == 413
    assert upload.status_code != 413
