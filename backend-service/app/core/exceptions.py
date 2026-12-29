"""
Standardized Exception Handlers
Returns error responses in the consistent ErrorResponse envelope format.
"""

import logging
from fastapi import FastAPI, Request, status, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.schemas.common import ErrorResponse, ErrorDetail, ErrorCodes, RequestMeta
from app.core.error_text import WRONG_SHAPE, error_message
from app.services.ops_errors import record_request_error

logger = logging.getLogger(__name__)


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Handle FastAPI's built-in HTTPException."""
    if exc.status_code >= 500:
        await record_request_error(request, exc.status_code, exc, message=str(exc.detail))
    error_code = ErrorCodes.INTERNAL_ERROR

    # Map status codes to standard error codes
    if exc.status_code == status.HTTP_400_BAD_REQUEST:
        error_code = ErrorCodes.INVALID_INPUT
    elif exc.status_code == status.HTTP_401_UNAUTHORIZED:
        error_code = ErrorCodes.AUTH_INVALID
    elif exc.status_code == status.HTTP_403_FORBIDDEN:
        error_code = ErrorCodes.AUTH_FORBIDDEN
    elif exc.status_code == status.HTTP_404_NOT_FOUND:
        error_code = ErrorCodes.NOT_FOUND
    elif exc.status_code == status.HTTP_409_CONFLICT:
        error_code = ErrorCodes.CONFLICT
    elif exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        error_code = ErrorCodes.RATE_LIMITED

    error_response = ErrorResponse(
        error=ErrorDetail(
            code=getattr(exc, "code", None) or error_code,
            message=str(exc.detail),
            details=getattr(exc, "details", None)
        ),
        meta=RequestMeta(
            request_id=getattr(request.state, "request_id", "unknown")
        )
    )
    
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.model_dump(mode="json"),
        headers=getattr(exc, "headers", None)
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle Pydantic validation errors."""
    # exc.errors() can include the raw exception instance in a validator's
    # ctx (e.g. a field_validator that raises ValueError(...)) — not JSON
    # serializable on its own, so it must go through jsonable_encoder first.
    error_response = ErrorResponse(
        error=ErrorDetail(
            code=ErrorCodes.VALIDATION_ERROR,
            message="Validation failed",
            details={"errors": jsonable_encoder(exc.errors())}
        ),
        meta=RequestMeta(
            request_id=getattr(request.state, "request_id", "unknown")
        )
    )
    
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=error_response.model_dump(mode="json")
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all for any unhandled exceptions."""
    if isinstance(exc, WRONG_SHAPE):  # its traceback quotes the value too
        logger.error("Unhandled %s: %s", type(exc).__name__, error_message(exc))
    else:
        logger.exception(f"Unhandled exception: {exc}")
    await record_request_error(request, status.HTTP_500_INTERNAL_SERVER_ERROR, exc)

    error_response = ErrorResponse(
        error=ErrorDetail(
            code=ErrorCodes.INTERNAL_ERROR,
            message="An internal server error occurred",
            details={"type": type(exc).__name__, **({"message": error_message(exc)} if settings.DEBUG else {})}
        ),
        meta=RequestMeta(
            request_id=getattr(request.state, "request_id", "unknown")
        )
    )
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=error_response.model_dump(mode="json")
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    # Named, so they are answered inside the app: after the catch-all the server logs the whole error.
    for wrong_shape in WRONG_SHAPE:
        app.add_exception_handler(wrong_shape, unhandled_exception_handler)
