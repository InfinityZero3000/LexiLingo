"""Authenticating a request costs one SELECT, however many permissions the role has."""

from datetime import timedelta

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import event

from app.core.dependencies import get_current_user
from app.core.security import create_access_token


class _Counter:
    def __init__(self, engine):
        self.engine = engine.sync_engine
        self.statements: list[str] = []

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *_args):
        event.remove(self.engine, "before_cursor_execute", self._record)

    def _record(self, _conn, _cursor, statement, *_rest):
        self.statements.append(statement)


@pytest.mark.asyncio
async def test_admin_with_permissions_authenticates_in_one_select(db_session, admin_user):
    token = create_access_token({"sub": str(admin_user.id), "role": "admin"}, timedelta(minutes=5))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    role_slug, role_level = admin_user.role.slug, admin_user.role.level
    db_session.expunge_all()

    with _Counter(db_session.bind) as queries:
        user = await get_current_user(credentials=creds, db=db_session)

    assert len(queries.statements) == 1, queries.statements
    assert not any("role_permissions" in s for s in queries.statements)
    assert (user.role.slug, user.role.level) == (role_slug, role_level)


@pytest.mark.asyncio
async def test_learner_without_role_authenticates_in_one_select(db_session, test_user):
    token = create_access_token({"sub": str(test_user.id), "role": "user"}, timedelta(minutes=5))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    db_session.expunge_all()

    with _Counter(db_session.bind) as queries:
        user = await get_current_user(credentials=creds, db=db_session)

    assert len(queries.statements) == 1, queries.statements
    assert user.id == test_user.id


@pytest.mark.asyncio
async def test_error_and_slow_responses_keep_their_log_line(caplog):
    import logging

    from starlette.requests import Request
    from starlette.responses import PlainTextResponse

    from app.core.middleware import RequestLoggingMiddleware

    async def _app(scope, receive, send):
        raise AssertionError("explicit downstream handler only")

    def _req():
        return Request({"type": "http", "method": "GET", "path": "/x", "headers": [],
                        "client": ("1.2.3.4", 1), "query_string": b""})

    middleware = RequestLoggingMiddleware(_app)
    with caplog.at_level(logging.INFO, logger="app.core.middleware"):
        async def ok(request):
            return PlainTextResponse("ok")

        async def bad(request):
            return PlainTextResponse("no", status_code=500)

        await middleware.dispatch(_req(), ok)
        quiet = [r for r in caplog.records if r.getMessage().startswith("Response:")]
        await middleware.dispatch(_req(), bad)
        loud = [r for r in caplog.records if r.getMessage().startswith("Response:")]

    assert quiet == []
    assert len(loud) == 1 and "Status: 500" in loud[0].getMessage()
