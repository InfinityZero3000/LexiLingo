"""Admin routes: image uploads and PDF text."""

import logging
import uuid

import anyio
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)

from app.core.config import settings
from app.core.dependencies import require_resource
from app.models.user import User
from app.routes.admin_courses import (
    require_badge_upload,
    require_content,
    require_courses,
)
from app.schemas.response import ApiResponse
from app.services.admin_import import _read_import_text
from app.services.image_optimizer import optimize_image
from app.services.media_storage import save_media

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])

@router.post("/import/extract-pdf-text", response_model=ApiResponse[dict])
async def extract_pdf_text(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_content),
) -> ApiResponse[dict]:
    """Extract text from a PDF for the existing course text parser."""
    text = await _read_import_text(file, pdf_only=True)

    return ApiResponse(success=True, message="PDF text extracted", data={"text": text})


_IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
)


def _sniff_image_extension(contents: bytes) -> str | None:
    for magic, ext in _IMAGE_SIGNATURES:
        if contents.startswith(magic):
            return ext
    if contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return ".webp"
    return None


async def _save_uploaded_image(file: UploadFile, subdir: str) -> tuple[str, str]:
    """Validate and store an admin image upload; returns (relative url path, filename)."""
    allowed_types = ["image/png", "image/jpeg", "image/webp"]
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type: {file.content_type}. Allowed: {', '.join(allowed_types)}"
        )

    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File too large. Maximum 2MB allowed."
        )

    # The content type is whatever the client claimed; the bytes decide what is stored.
    extension = _sniff_image_extension(contents)
    if extension is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content is not a PNG, JPEG or WEBP image.",
        )

    contents, extension = await anyio.to_thread.run_sync(optimize_image, contents, extension)

    filename = f"{uuid.uuid4().hex}{extension}"
    return await save_media(subdir, filename, contents), filename


def _public_media_url(request: Request, path: str) -> str:
    origin = settings.MEDIA_PUBLIC_BASE_URL.rstrip("/") or str(request.base_url).rstrip("/")
    return f"{origin}{path}"


@router.post("/upload/badge", response_model=ApiResponse[dict])
async def upload_badge_image(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_badge_upload)
):
    """Upload a badge image (PNG, JPG, WEBP, up to 2MB); returns its relative URL path."""
    url, filename = await _save_uploaded_image(file, "badges")
    return ApiResponse(
        success=True,
        message="Badge image uploaded successfully",
        data={"url": url, "filename": filename},
    )


@router.post("/upload/banner", response_model=ApiResponse[dict])
async def upload_banner_image(
    request: Request,
    file: UploadFile = File(...),
    admin_user: User = Depends(require_resource("banners")),
) -> ApiResponse[dict]:
    """Upload a banner image; the URL is absolute because the app renders it without a base URL."""
    path, filename = await _save_uploaded_image(file, "banners")
    return ApiResponse(
        success=True,
        message="Banner image uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )


COURSE_IMAGE_SUBDIRS: dict[str, str] = {
    "thumbnail": "courses",
    "unit": "units",
    "exercise": "exercises",
}


@router.post("/upload/course-image", response_model=ApiResponse[dict])
async def upload_course_image(
    request: Request,
    kind: str = Query("thumbnail", pattern="^(thumbnail|unit|exercise)$"),
    file: UploadFile = File(...),
    admin_user: User = Depends(require_courses),
) -> ApiResponse[dict]:
    """Upload a course thumbnail, unit icon or exercise image; returns an absolute URL."""
    path, filename = await _save_uploaded_image(file, COURSE_IMAGE_SUBDIRS[kind])
    return ApiResponse(
        success=True,
        message="Image uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )


@router.post("/upload/shop-icon", response_model=ApiResponse[dict])
async def upload_shop_icon(
    request: Request,
    file: UploadFile = File(...),
    admin_user: User = Depends(require_resource("shop")),
) -> ApiResponse[dict]:
    """Upload a shop item icon; avatar items render it as a network image, so the URL is absolute."""
    path, filename = await _save_uploaded_image(file, "shop")
    return ApiResponse(
        success=True,
        message="Shop icon uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )
