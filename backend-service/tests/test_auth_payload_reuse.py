"""Verified bearer payload reuse preserves authentication boundaries."""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from uuid import uuid4
from unittest.mock import AsyncMock, Mock

import jwt
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.security import HTTPAuthorizationCredentials
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import dependencies, middleware, security
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.middleware import RateLimitMiddleware
from app.models.user import User
from app.models.rbac import Permission, Role, RolePermission
from starlette.types import Message, Receive, Scope, Send


@pytest.fixture
def active_limiter(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    check = AsyncMock(return_value=(True, 59, 999))
    monkeypatch.setattr(RateLimitMiddleware, "_testing", False)
    monkeypatch.setattr(RateLimitMiddleware, "_check_redis", check)
    monkeypatch.setattr(RateLimitMiddleware, "_allowlist", staticmethod(set))
    return check


@pytest.fixture
def memory_users() -> tuple[User, User]:
    return tuple(
        User(
            id=uuid4(), email=f"{name}@example.com", username=name,
            hashed_password="test-hash", is_active=True, is_verified=True,
            level="A1", certified_level="A1", created_at=datetime.now(timezone.utc),
            role=None,
        )
        for name in ("learner", "other")
    )


@pytest.fixture
def memory_db(memory_users: tuple[User, User]) -> Mock:
    db = Mock(spec=AsyncSession)

    async def execute(statement: Any) -> Mock:
        user_id = next(iter(statement.compile().params.values()))
        user = next((user for user in memory_users if user.id == user_id), None)
        return Mock(scalar_one_or_none=Mock(return_value=user))

    db.execute = AsyncMock(side_effect=execute)
    db.commit = AsyncMock()
    db.in_transaction.return_value = False
    return db


@pytest.fixture
async def sqlite_auth_session() -> AsyncIterator[tuple[AsyncSession, User]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection, tables=[Role.__table__, Permission.__table__, RolePermission.__table__, User.__table__],
                )
            )
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            role = Role(name="Admin", slug="admin", level=1)
            user = User(
                email="sqlite@example.com", username="sqliteuser", hashed_password="test-hash",
                display_name="Original name", is_active=True, role=role,
            )
            session.add(user)
            await session.commit()
            yield session, user
    finally:
        await engine.dispose()


@pytest.fixture
async def real_client(memory_db: Mock) -> AsyncIterator[AsyncClient]:
    from app.main import app

    async def session() -> AsyncIterator[Mock]:
        yield memory_db

    app.dependency_overrides[get_db] = session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
async def optional_client(memory_db: Mock) -> AsyncIterator[AsyncClient]:
    app = FastAPI()

    async def session() -> AsyncIterator[Mock]:
        yield memory_db

    @app.get("/optional")
    async def optional(user: User | None = Depends(dependencies.get_current_user_optional)) -> dict[str, Any]:
        return {"user": str(user.id) if user else None}

    app.dependency_overrides[get_db] = session
    app.add_middleware(RateLimitMiddleware)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_real_app_verifies_authenticated_request_once(
    real_client: AsyncClient,
    memory_users: tuple[User, User],
    active_limiter: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_user = memory_users[0]
    token = security.create_access_token({"sub": str(test_user.id)})
    decode = Mock(wraps=security.decode_token)
    monkeypatch.setattr(security, "decode_token", decode)
    monkeypatch.setattr(dependencies, "decode_token", decode)
    blacklist = AsyncMock(return_value=False)
    monkeypatch.setattr(dependencies.TokenBlacklist, "is_blacklisted", blacklist)

    response = await real_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(test_user.id)
    assert response.headers["X-RateLimit-Remaining-Minute"] == "59"
    decode.assert_called_once_with(token)
    blacklist.assert_awaited_once_with(token)
    active_limiter.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["blacklisted", "expired", "forged", "wrong-type", "inactive", "password-changed"])
async def test_invalid_tokens_keep_required_and_optional_contracts(
    failure: str,
    real_client: AsyncClient,
    optional_client: AsyncClient,
    memory_db: Mock,
    memory_users: tuple[User, User],
    active_limiter: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_user = memory_users[0]
    token = security.create_user_access_token(test_user.id, test_user.hashed_password)
    if failure == "expired":
        token = security.create_access_token({"sub": str(test_user.id)}, timedelta(seconds=-10))
    elif failure == "forged":
        payload = security.decode_token(token)
        assert payload is not None
        token = jwt.encode(payload, "forged-secret-with-at-least-thirty-two-characters", algorithm=settings.ALGORITHM)
    elif failure == "wrong-type":
        token = security.create_refresh_token({"sub": str(test_user.id)})
    elif failure == "inactive":
        test_user.is_active = False
        await memory_db.commit()
    elif failure == "password-changed":
        test_user.hashed_password = "changed-password-hash"
        await memory_db.commit()
    blacklist = AsyncMock(return_value=failure == "blacklisted")
    monkeypatch.setattr(dependencies.TokenBlacklist, "is_blacklisted", blacklist)
    firebase = Mock(side_effect=AssertionError("Local token must not reach Firebase"))
    monkeypatch.setattr(dependencies, "verify_firebase_token", firebase)
    headers = {"Authorization": f"Bearer {token}"}

    required = await real_client.get("/api/v1/auth/me", headers=headers)
    optional = await optional_client.get("/optional", headers=headers)

    assert required.status_code == 401, required.text
    assert set(required.json()) == {"error", "meta"}
    assert required.json()["error"] == {
        "code": "AUTH_INVALID", "message": "Invalid authentication token", "details": None,
    }
    assert set(required.json()["meta"]) == {"request_id", "timestamp"}
    assert optional.status_code == 200, optional.text
    assert optional.json() == {"user": None}
    assert active_limiter.await_count == 2
    assert blacklist.await_count == 2
    firebase.assert_not_called()


@pytest.mark.asyncio
async def test_optional_payload_is_request_local_and_missing_auth_is_anonymous(
    optional_client: AsyncClient,
    memory_users: tuple[User, User],
    active_limiter: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decode = Mock(wraps=security.decode_token)
    monkeypatch.setattr(security, "decode_token", decode)
    monkeypatch.setattr(dependencies, "decode_token", decode)
    for user in memory_users:
        token = security.create_access_token({"sub": str(user.id)})
        response = await optional_client.get("/optional", headers={"Authorization": f"Bearer {token}"})
        assert response.json() == {"user": str(user.id)}
    anonymous = await optional_client.get("/optional")
    assert anonymous.json() == {"user": None}
    assert decode.call_count == 2
    assert active_limiter.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("optional", [False, True])
async def test_cached_payload_requires_exact_raw_token_match(
    optional: bool,
    memory_db: Mock,
    memory_users: tuple[User, User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_user, admin_user = memory_users
    first = security.create_access_token({"sub": str(test_user.id)})
    second = security.create_access_token({"sub": str(admin_user.id)})
    request = Request({"type": "http", "state": {"_verified_bearer": (first, security.decode_token(first))}})
    decode = Mock(wraps=security.decode_token)
    monkeypatch.setattr(dependencies, "decode_token", decode)
    dependency = dependencies.get_current_user_optional if optional else dependencies.get_current_user

    user = await dependency(
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=second),
        db=memory_db,
        request=request,
    )

    assert user is not None and user.id == admin_user.id
    decode.assert_called_once_with(second)


@pytest.mark.asyncio
async def test_failed_verification_is_never_cached_as_a_valid_payload() -> None:
    request = Request({"type": "http", "headers": [(b"authorization", b"Bearer forged.token.value")]})
    assert RateLimitMiddleware._limit_key(request, "127.0.0.1") == "127.0.0.1"
    assert not hasattr(request.state, "_verified_bearer")


async def _assert_optional_auth_one_select_and_later_write(
    db_session: AsyncSession,
    admin_user: User,
) -> None:
    user_id = admin_user.id
    token = security.create_access_token({"sub": str(user_id)})
    db_session.expunge_all()
    statements: list[str] = []

    def record(_connection: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        statements.append(statement)

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        user = await dependencies.get_current_user_optional(
            credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db=db_session,
        )
        assert user is not None
        assert user.role.slug == "admin"
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert len(statements) == 1, statements
    assert statements[0].lstrip().upper().startswith("SELECT")
    assert "JOIN roles" in statements[0]
    assert "role_permissions" not in statements[0]
    assert not db_session.in_transaction()
    user.display_name = "Written after optional authentication"
    await db_session.commit()
    db_session.expunge_all()
    saved = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert saved.display_name == "Written after optional authentication"


@pytest.mark.asyncio
@pytest.mark.parametrize("optional", [False, True])
async def test_external_token_still_uses_firebase_fallback(
    optional: bool,
    memory_db: Mock,
    memory_users: tuple[User, User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_user = memory_users[0]
    claims = {"sub": "firebase-user", "auth_time": 123}
    verify = Mock(return_value=claims)
    lookup = AsyncMock(return_value=test_user)
    monkeypatch.setattr(dependencies, "verify_firebase_token", verify)
    monkeypatch.setattr(dependencies, "get_or_create_user_from_claims", lookup)
    request = Request({"type": "http", "headers": [(b"authorization", b"Bearer firebase-token")]})
    assert RateLimitMiddleware._limit_key(request, "127.0.0.1") == "127.0.0.1"
    dependency = dependencies.get_current_user_optional if optional else dependencies.get_current_user

    user = await dependency(
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials="firebase-token"),
        db=memory_db,
        request=request,
    )

    assert user is not None and user.id == test_user.id
    verify.assert_called_once_with("firebase-token")
    lookup.assert_awaited_once_with(memory_db, claims)


async def _assert_optional_auth_preserves_unfinished_writes(
    flushed: bool,
    db_session: AsyncSession,
    test_user: User,
) -> None:
    user_id, original_name = test_user.id, test_user.display_name
    token = security.create_access_token({"sub": str(user_id)})
    test_user.display_name = "Unfinished optional auth write"
    if flushed:
        await db_session.flush()

    user = await dependencies.get_current_user_optional(
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db=db_session,
    )

    assert user is not None
    assert db_session.in_transaction()
    await db_session.rollback()
    db_session.expunge_all()
    saved = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert saved.display_name == original_name


@pytest.mark.asyncio
async def test_optional_auth_one_select_and_later_write_on_sqlite(
    sqlite_auth_session: tuple[AsyncSession, User],
) -> None:
    session, user = sqlite_auth_session
    await _assert_optional_auth_one_select_and_later_write(session, user)


@pytest.mark.asyncio
@pytest.mark.parametrize("flushed", [False, True])
async def test_optional_auth_preserves_unfinished_writes_on_sqlite(
    flushed: bool,
    sqlite_auth_session: tuple[AsyncSession, User],
) -> None:
    session, user = sqlite_auth_session
    await _assert_optional_auth_preserves_unfinished_writes(flushed, session, user)


async def _logged_response(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.mark.asyncio
async def test_disabled_request_logs_do_not_build_url_or_emit_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unused_url(request: Request) -> None:
        raise AssertionError("A disabled log must not evaluate request.url")

    monkeypatch.setattr(Request, "url", property(unused_url))
    monkeypatch.setattr(middleware.logger, "isEnabledFor", Mock(return_value=False))
    monkeypatch.setattr(middleware, "record_request_error", AsyncMock())
    debug = Mock()
    log = Mock()
    monkeypatch.setattr(middleware.logger, "debug", debug)
    monkeypatch.setattr(middleware.logger, "log", log)
    app = middleware.RequestLoggingMiddleware(_logged_response)
    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b""}

    async def send(message: Message) -> None:
        messages.append(message)

    await app({"type": "http", "method": "GET", "path": "/sample", "headers": []}, receive, send)

    debug.assert_not_called()
    log.assert_not_called()
    assert dict(messages[0]["headers"])[b"x-response-time"].endswith(b"ms")


@pytest.mark.asyncio
async def test_enabled_request_logs_preserve_exact_messages(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(middleware.time, "time", lambda: 100.0)
    monkeypatch.setattr(middleware, "record_request_error", AsyncMock())
    app = middleware.RequestLoggingMiddleware(_logged_response)
    with caplog.at_level(logging.DEBUG, logger="app.core.middleware"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/sample")

    records = [(record.levelno, record.getMessage()) for record in caplog.records if record.name == "app.core.middleware"]
    assert records == [
        (logging.DEBUG, "Request: GET /sample from 127.0.0.1"),
        (logging.DEBUG, "Response: GET /sample Status: 200 Duration: 0.00ms"),
    ]
    assert response.headers["X-Response-Time"] == "0.00ms"


@pytest.mark.asyncio
async def test_optional_auth_loads_role_in_one_select_then_session_can_write(
    db_session: AsyncSession,
    admin_user: User,
) -> None:
    await _assert_optional_auth_one_select_and_later_write(db_session, admin_user)


@pytest.mark.asyncio
@pytest.mark.parametrize("flushed", [False, True])
async def test_optional_auth_never_commits_unfinished_writes(
    flushed: bool,
    db_session: AsyncSession,
    test_user: User,
) -> None:
    await _assert_optional_auth_preserves_unfinished_writes(flushed, db_session, test_user)
