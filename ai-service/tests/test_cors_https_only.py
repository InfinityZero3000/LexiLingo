"""In production no plain-http origin gets a CORS grant from ai-service."""
import re

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from api.core.config import Settings
from api.core.cors import HttpsOnlyCORSMiddleware


def _client(https_only: bool) -> TestClient:
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(
        HttpsOnlyCORSMiddleware, https_only=https_only,
        allow_origin_regex=r"https?://([a-zA-Z0-9-]+\.)*lexilingo\.me(:\d+)?",
        allow_credentials=True, allow_methods=["GET"],
    )
    return TestClient(app)


def test_http_origin_refused_in_production_https_granted():
    assert "access-control-allow-origin" not in _client(True).get(
        "/", headers={"Origin": "http://www.lexilingo.me"}
    ).headers
    granted = _client(True).get("/", headers={"Origin": "https://admin.lexilingo.me"})
    assert granted.headers["access-control-allow-origin"] == "https://admin.lexilingo.me"


def test_default_regex_is_https_and_names_the_web_apps():
    regex = Settings.model_fields["CORS_ALLOW_ORIGIN_REGEX"].default
    assert re.fullmatch(regex, "https://www.lexilingo.me")
    assert not re.fullmatch(regex, "http://www.lexilingo.me")
    assert not re.fullmatch(regex, "https://any.lexilingo.me")


def test_main_uses_the_https_only_middleware():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "api" / "main.py").read_text()
    assert "HttpsOnlyCORSMiddleware" in source
    assert "    CORSMiddleware," not in source
