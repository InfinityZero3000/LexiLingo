"""An HTTP refusal a client can act on."""
from typing import Any

from fastapi import HTTPException


def refusal(
    status_code: int, message: str, details: dict[str, Any] | None = None, code: str | None = None
) -> HTTPException:
    """The global handler puts `details` in `error.details`; a dict `detail`
    would reach the client as a Python repr. `code` replaces the status-derived error code."""
    error = HTTPException(status_code=status_code, detail=message)
    error.details = details
    if code:
        error.code = code
    return error
