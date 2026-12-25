"""The web host (lexilingo.me, Vercel) serves its own copy of the App Links files.

Android and iOS verify them on the app-link host, which is the web app, not this API.
The copy in flutter-app/web/.well-known must say what these routes say.
"""
import json
from pathlib import Path

import pytest

from app.routes.well_known import apple_app_site_association, assetlinks

WEB_WELL_KNOWN = Path(__file__).resolve().parents[2] / "flutter-app" / "web" / ".well-known"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "filename"),
    [(assetlinks, "assetlinks.json"), (apple_app_site_association, "apple-app-site-association")],
)
async def test_web_copy_matches_the_backend(route, filename: str) -> None:
    served = json.loads((await route()).body)
    web_copy = json.loads((WEB_WELL_KNOWN / filename).read_text())
    assert web_copy == served, f"update flutter-app/web/.well-known/{filename}"
