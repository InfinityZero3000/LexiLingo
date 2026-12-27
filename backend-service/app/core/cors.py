"""CORS that never lets a plain-http page read a credentialed response in production."""
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp


class HttpsOnlyCORSMiddleware(CORSMiddleware):
    """CORSMiddleware that, with `https_only`, refuses every origin not on https://, whatever
    the configured list or regex says: an http page can be altered on the network path."""

    def __init__(self, app: ASGIApp, *, https_only: bool, **kwargs: object) -> None:
        super().__init__(app, **kwargs)  # type: ignore[arg-type]
        self.https_only = https_only

    def is_allowed_origin(self, origin: str) -> bool:
        if self.https_only and not origin.startswith("https://"):
            return False
        return super().is_allowed_origin(origin)
