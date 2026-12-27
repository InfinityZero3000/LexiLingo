"""In production no plain-http origin gets a CORS grant, whatever the configured regex says."""
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.core.config import Settings
from app.core.cors import HttpsOnlyCORSMiddleware

BROAD = r"https?://([a-zA-Z0-9-]+\.)*lexilingo\.me(:\d+)?"


def _client(https_only: bool, regex: str = BROAD) -> TestClient:
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(
        HttpsOnlyCORSMiddleware, https_only=https_only, allow_origin_regex=regex,
        allow_credentials=True, allow_methods=["GET"],
    )
    return TestClient(app)


@pytest.mark.parametrize("origin", ["http://www.lexilingo.me", "http://admin.lexilingo.me"])
def test_http_origins_get_no_grant_in_production(origin):
    response = _client(True).get("/", headers={"Origin": origin})
    assert "access-control-allow-origin" not in response.headers
    preflight = _client(True).options(
        "/", headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
    )
    assert preflight.status_code == 400


def test_https_origins_still_work_and_development_is_unchanged():
    granted = _client(True).get("/", headers={"Origin": "https://www.lexilingo.me"})
    assert granted.headers["access-control-allow-origin"] == "https://www.lexilingo.me"
    dev = _client(False).get("/", headers={"Origin": "http://www.lexilingo.me"})
    assert dev.headers["access-control-allow-origin"] == "http://www.lexilingo.me"


def test_the_default_regex_names_the_two_web_apps_only():
    import re

    regex = Settings.model_fields["CORS_ALLOW_ORIGIN_REGEX"].default
    for origin in ("https://lexilingo.me", "https://www.lexilingo.me", "https://admin.lexilingo.me"):
        assert re.fullmatch(regex, origin)
    for origin in (
        "http://www.lexilingo.me", "https://old.lexilingo.me", "https://www.lexilingo.me:8443",
        "https://www.lexilingo.me.evil.io",
    ):
        assert not re.fullmatch(regex, origin)
