"""
Serves /.well-known/ files required for Android App Links and iOS Universal Links.

Android: https://www.lexilingo.me/.well-known/assetlinks.json
iOS:     https://www.lexilingo.me/.well-known/apple-app-site-association

The app declares both www.lexilingo.me and the apex; each host must answer these
without a redirect. The web host (Vercel) serves the copy in flutter-app/web/.well-known.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import settings

router = APIRouter(tags=["Well-Known"])

IOS_BUNDLE_IDS = ("com.lexilingo.lexilingoApp", "com.nhthang.lexilingoApp")


@router.get("/.well-known/assetlinks.json", include_in_schema=False)
async def assetlinks() -> JSONResponse:
    payload = [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": "com.lexilingo.lexilingo_app",
                "sha256_cert_fingerprints": [settings.ANDROID_SHA256_FINGERPRINT],
            },
        }
    ]
    return JSONResponse(content=payload, media_type="application/json")


@router.get("/.well-known/apple-app-site-association", include_in_schema=False)
async def apple_app_site_association() -> JSONResponse:
    # Both ids: Xcode builds com.lexilingo, the older registration was com.nhthang.
    bundle_ids = dict.fromkeys([settings.IOS_BUNDLE_ID, *IOS_BUNDLE_IDS])
    paths = [
        "/vocabulary/review",
        "/course/*",
        "/lesson/*",
        "/leaderboard",
        "/achievement/*",
        "/referral/*",
        "/settings",
    ]
    payload = {
        "applinks": {
            "apps": [],
            "details": [
                {"appID": f"{settings.IOS_TEAM_ID}.{bundle_id}", "paths": paths}
                for bundle_id in bundle_ids
            ],
        }
    }
    return JSONResponse(content=payload, media_type="application/json")
