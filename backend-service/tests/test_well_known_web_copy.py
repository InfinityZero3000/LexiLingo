"""The web host (www.lexilingo.me, Vercel) serves its own copy of the App Links files.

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


FLUTTER_APP = WEB_WELL_KNOWN.parents[1]


def test_public_links_use_a_host_the_app_declares() -> None:
    """Links built on APP_PUBLIC_URL open the app only on a declared, verified host."""
    from urllib.parse import urlparse

    from app.core.config import Settings

    host = urlparse(Settings.model_fields["APP_PUBLIC_URL"].default).netloc
    manifest = (FLUTTER_APP / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text()
    entitlements = (FLUTTER_APP / "ios" / "Runner" / "Runner.entitlements").read_text()
    assert host == "www.lexilingo.me", "the apex redirects to www; build links on www"
    assert f'android:host="{host}"' in manifest
    assert f"<string>applinks:{host}</string>" in entitlements
    # iOS checks each domain on its own; Android <= 11 fails every autoVerify host when one
    # fails, and the apex answers 307 until the Vercel redirect is removed (D-022).
    assert "<string>applinks:lexilingo.me</string>" in entitlements
    assert 'android:host="lexilingo.me"' not in manifest


@pytest.mark.asyncio
async def test_android_claims_the_same_paths_as_ios() -> None:
    """Without paths the filter claims the whole site on www, account-action links included."""
    import re

    served = json.loads((await apple_app_site_association()).body)
    ios_paths = set(served["applinks"]["details"][0]["paths"])
    manifest = (FLUTTER_APP / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text()
    android = {p for p in re.findall(r'android:path="([^"]+)"', manifest)}
    android |= {f"{p}*" for p in re.findall(r'android:pathPrefix="([^"]+)"', manifest)}
    assert android == ios_paths
