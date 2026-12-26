"""Which app versions may still run; read by the app before sign-in."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings

router = APIRouter()


class PlatformVersion(BaseModel):
    min_version: str
    latest_version: str
    store_url: str


class AppVersions(BaseModel):
    ios: PlatformVersion
    android: PlatformVersion


@router.get("/app-version", response_model=AppVersions)
async def get_app_versions() -> AppVersions:
    """An empty `min_version` blocks nobody; an empty `store_url` hides the store button."""
    return AppVersions(
        ios=PlatformVersion(
            min_version=settings.APP_MIN_VERSION_IOS,
            latest_version=settings.APP_LATEST_VERSION_IOS,
            store_url=settings.APP_STORE_URL_IOS,
        ),
        android=PlatformVersion(
            min_version=settings.APP_MIN_VERSION_ANDROID,
            latest_version=settings.APP_LATEST_VERSION_ANDROID,
            store_url=settings.APP_STORE_URL_ANDROID,
        ),
    )
