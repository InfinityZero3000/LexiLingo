import base64
import hashlib
import hmac
import json
import os

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from httpx import ASGITransport, AsyncClient
import jwt

from api.core.auth import _decode_backend_jwt, _jwt_secret, get_current_user
from api.routes import ai as ai_route
from api.routes import chat as chat_route


@pytest.mark.asyncio
async def test_get_current_user_accepts_valid_access_token(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("ALGORITHM", "HS256")

    token = jwt.encode(
        {
            "sub": "user-123",
            "type": "access",
            "iss": "lexilingo-backend",
            "aud": "lexilingo-services",
        },
        os.environ["SECRET_KEY"],
        algorithm=os.environ["ALGORITHM"],
    )
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    user = await get_current_user(credentials=credentials)

    assert user.user_id == "user-123"
    assert user.token_type == "access"


@pytest.mark.asyncio
async def test_get_current_user_rejects_missing_or_invalid_token(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("ALGORITHM", "HS256")

    with pytest.raises(HTTPException) as missing_exc:
        await get_current_user(credentials=None)
    assert missing_exc.value.status_code == 401

    bad_credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="not-a-jwt",
    )
    with pytest.raises(HTTPException) as invalid_exc:
        await get_current_user(credentials=bad_credentials)
    assert invalid_exc.value.status_code == 401


def test_decode_backend_jwt_requires_access_token_type(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("ALGORITHM", "HS256")

    refresh_token = jwt.encode(
        {
            "sub": "user-123",
            "type": "refresh",
            "iss": "lexilingo-backend",
            "aud": "lexilingo-services",
        },
        os.environ["SECRET_KEY"],
        algorithm=os.environ["ALGORITHM"],
    )

    assert _decode_backend_jwt(refresh_token) is None


def test_jwt_secret_does_not_accept_legacy_aliases(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "legacy-secret")
    monkeypatch.setenv("AI_JWT_SECRET_KEY", "legacy-ai-secret")

    assert _jwt_secret() == ""


@pytest.mark.asyncio
async def test_legacy_chat_routes_require_bearer_token():
    app = FastAPI()
    app.include_router(chat_route.router, prefix="/api/v1/chat")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/chat/sessions",
            json={"user_id": "user-123", "title": "Test"},
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_trace_cag_analyze_is_admin_key_only(monkeypatch):
    """A learner token here would reach the chat pipeline past the Free cap."""
    monkeypatch.setenv("AI_ADMIN_API_KEY", "admin-secret")
    app = FastAPI()
    app.include_router(ai_route.router, prefix="/api/v1/ai")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        no_key = await client.post(
            "/api/v1/ai/trace-cag/analyze",
            json={"text": "hello", "session_id": "s1"},
        )
        learner_token = await client.post(
            "/api/v1/ai/trace-cag/analyze",
            json={"text": "hello", "session_id": "s1"},
            headers={"Authorization": "Bearer learner-token"},
        )

    assert no_key.status_code == 403
    assert learner_token.status_code == 403


@pytest.mark.asyncio
async def test_warmup_is_admin_key_only(monkeypatch):
    """Startup warms the models; an open trigger let anyone make the service reload them."""
    monkeypatch.setenv("AI_ADMIN_API_KEY", "admin-secret")
    app = FastAPI()
    app.include_router(ai_route.router, prefix="/api/v1/ai")
    preload = AsyncMock()
    gateway = MagicMock(preload_models=preload)

    with patch("api.services.model_gateway.get_model_gateway", return_value=gateway):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            anonymous = await client.post("/api/v1/ai/warmup")
            admin = await client.post("/api/v1/ai/warmup", headers={"X-Admin-Key": "admin-secret"})

    assert anonymous.status_code == 403
    assert admin.status_code == 200
    preload.assert_awaited_once()


def _analyze_app(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "admin-secret")
    pipeline = MagicMock(analyze=AsyncMock(return_value={"ok": True}))
    monkeypatch.setattr(ai_route, "get_trace_cag", AsyncMock(return_value=pipeline))
    app = FastAPI()
    app.include_router(ai_route.router, prefix="/api/v1/ai")
    return app, pipeline


@pytest.mark.asyncio
async def test_trace_cag_analyze_takes_the_profile_from_the_backend(monkeypatch):
    app, pipeline = _analyze_app(monkeypatch)
    backend = AsyncMock(return_value={"level": "A2"})
    monkeypatch.setattr(ai_route, "backend_profile", backend)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/ai/trace-cag/analyze",
            json={"text": "hi", "session_id": "s1", "user_id": "u1", "learner_profile": {"level": "C2"}},
            headers={"X-Admin-Key": "admin-secret"},
        )

    assert response.status_code == 200
    backend.assert_awaited_once_with("u1")
    kwargs = pipeline.analyze.await_args.kwargs
    assert kwargs["learner_profile"] == {"level": "A2"}
    assert kwargs["user_id"] == "u1"


@pytest.mark.asyncio
async def test_trace_cag_analyze_runs_a_supplied_profile_anonymously_and_uncached(monkeypatch):
    app, pipeline = _analyze_app(monkeypatch)
    backend = AsyncMock(return_value={"level": "A2"})
    monkeypatch.setattr(ai_route, "backend_profile", backend)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/ai/trace-cag/analyze",
            json={
                "text": "hi", "session_id": "s1", "user_id": "u1",
                "learner_profile": {"level": "C2"}, "use_supplied_profile": True,
            },
            headers={"X-Admin-Key": "admin-secret"},
        )

    assert response.status_code == 200
    backend.assert_not_awaited()
    kwargs = pipeline.analyze.await_args.kwargs
    assert kwargs["learner_profile"] == {"level": "C2"}
    assert kwargs["user_id"] is None
    assert kwargs["cache_policy"] == "off"
    assert kwargs["conversation_history"] == []
    assert kwargs["defer_turn_metrics"] is True


@pytest.mark.asyncio
async def test_trace_cag_analyze_test_mode_without_a_profile_never_reads_the_learner(monkeypatch):
    app, pipeline = _analyze_app(monkeypatch)
    backend = AsyncMock(return_value={"level": "A2"})
    monkeypatch.setattr(ai_route, "backend_profile", backend)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/ai/trace-cag/analyze",
            json={"text": "hi", "session_id": "s1", "user_id": "u1", "use_supplied_profile": True},
            headers={"X-Admin-Key": "admin-secret"},
        )

    assert response.status_code == 200
    backend.assert_not_awaited()
    kwargs = pipeline.analyze.await_args.kwargs
    assert kwargs["learner_profile"] is None
    assert kwargs["user_id"] is None


@pytest.mark.asyncio
async def test_a_non_ascii_admin_key_is_refused_not_a_500(monkeypatch):
    """compare_digest raises TypeError on non-ASCII str; comparing bytes keeps it a plain 403."""
    monkeypatch.setenv("AI_ADMIN_API_KEY", "admin-secret")
    app = FastAPI()
    app.include_router(ai_route.router, prefix="/api/v1/ai")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/ai/warmup", headers={"X-Admin-Key": "clé-secrète".encode("latin-1")})

    assert response.status_code == 403


def _jose_hs256(claims: dict, secret: str) -> str:
    """Byte-for-byte what python-jose 3.5.0 emitted: compact JSON, header alg+typ, HS256."""
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = b64(json.dumps(claims, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64(sig)}"


_JOSE_SECRET = "s" * 32
_JOSE_CLAIMS = {
    "sub": "00000000-0000-0000-0000-000000000001",
    "type": "access",
    "iss": "lexilingo-backend",
    "aud": "lexilingo-services",
    "iat": 1700000000,
    "jti": "0123456789abcdef0123456789abcdef",
}
_JOSE_ACCESS = _jose_hs256({**_JOSE_CLAIMS, "exp": 4102444800}, _JOSE_SECRET)
_JOSE_EXPIRED = _jose_hs256({**_JOSE_CLAIMS, "exp": 1700000300}, _JOSE_SECRET)
_JOSE_WRONG_SIGNATURE = _jose_hs256({**_JOSE_CLAIMS, "exp": 4102444800}, "t" * 32)
_JOSE_VERIFICATION = _jose_hs256(
    {
        "sub": _JOSE_CLAIMS["sub"],
        "type": "verification",
        "purpose": "password_reset",
        "iat": 1700000000,
        "exp": 4102444800,
    },
    _JOSE_SECRET,
)


def test_token_minted_by_python_jose_still_verifies(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _JOSE_SECRET)
    monkeypatch.setenv("ALGORITHM", "HS256")

    payload = _decode_backend_jwt(_JOSE_ACCESS)

    assert payload is not None
    assert payload["sub"] == "00000000-0000-0000-0000-000000000001"


def test_expired_python_jose_token_is_rejected(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _JOSE_SECRET)
    monkeypatch.setenv("ALGORITHM", "HS256")
    monkeypatch.setenv("AI_JWT_LEEWAY_SECONDS", "15")

    assert _decode_backend_jwt(_JOSE_EXPIRED) is None


def test_python_jose_token_with_wrong_signature_is_rejected(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _JOSE_SECRET)
    monkeypatch.setenv("ALGORITHM", "HS256")

    assert _decode_backend_jwt(_JOSE_WRONG_SIGNATURE) is None


def test_wrong_audience_and_unsigned_tokens_are_rejected(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _JOSE_SECRET)
    monkeypatch.setenv("ALGORITHM", "HS256")
    claims = {"sub": "u", "type": "access", "iss": "lexilingo-backend"}

    wrong_aud = jwt.encode({**claims, "aud": "someone-else"}, _JOSE_SECRET, algorithm="HS256")
    unsigned = jwt.encode({**claims, "aud": "lexilingo-services"}, None, algorithm="none")

    assert _decode_backend_jwt(wrong_aud) is None
    assert _decode_backend_jwt(unsigned) is None
