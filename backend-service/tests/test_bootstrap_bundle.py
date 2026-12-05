"""Pure tests for the Home/Profile bootstrap bundle; no database needed."""
import inspect
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.routes import bootstrap
from app.services.bootstrap_bundle import Section, render_body, run_sections


class _FakeDb:
    def __init__(self) -> None:
        self.rollbacks = 0

    async def rollback(self) -> None:
        self.rollbacks += 1


class _Model(BaseModel):
    n: int


def _ok(value):
    async def handler(db):
        return value

    return handler


@pytest.mark.asyncio
async def test_a_failing_section_does_not_take_the_others_down():
    async def boom(db):
        raise RuntimeError("db exploded")

    async def forbidden(db):
        raise HTTPException(status_code=403, detail="no")

    db = _FakeDb()
    out = await run_sections(
        db,
        [
            Section("a", "/a", _ok({"x": 1})),
            Section("b", "/b", boom),
            Section("c", "/c", forbidden),
            Section("d", "/d", _ok(_Model(n=4))),
        ],
    )
    assert out["a"] == {"path": "/a", "status": 200, "body": {"x": 1}}
    assert out["b"]["status"] == 500 and out["b"]["body"] is None
    assert out["c"]["status"] == 403
    assert out["d"]["body"] == {"n": 4}
    assert db.rollbacks == 2, "a poisoned transaction must be cleared before the next section"


def test_render_body_handles_models_dicts_and_responses():
    assert render_body(_Model(n=1)) == {"n": 1}
    assert render_body({"k": [1, 2]}) == {"k": [1, 2]}
    assert render_body(JSONResponse({"ok": True})) == {"ok": True}


def test_every_section_calls_its_handler_with_arguments_it_accepts():
    user = SimpleNamespace()
    sections = bootstrap.build_sections(user)
    assert len({s.key for s in sections}) == len(sections)
    assert len({s.path for s in sections}) == len(sections)
    handlers = {
        "user": bootstrap.users.get_current_user_profile,
        "level_full": bootstrap.users.get_user_level_full,
        "streak": bootstrap.progress.get_my_streak,
        "weekly_progress": bootstrap.progress.get_weekly_progress,
        "enrolled_courses": bootstrap.courses.get_enrolled_courses,
        "daily_challenges": bootstrap.challenges.get_daily_challenges,
        "wallet": bootstrap.gamification.get_my_wallet,
        "xp_profile": bootstrap.xp.get_xp_profile,
        "proficiency_profile": bootstrap.proficiency.get_proficiency_profile,
    }
    assert {s.key for s in sections} == set(handlers)
    for fn in handlers.values():
        assert inspect.iscoroutinefunction(fn)
        params = inspect.signature(fn).parameters
        assert {"db", "current_user"} <= set(params)
        required = {n for n, p in params.items() if p.default is inspect.Parameter.empty}
        assert required <= {"db", "current_user"}, f"{fn.__name__} needs {required}"


def test_enrolled_path_matches_the_request_the_app_sends():
    enrolled = next(s for s in bootstrap.build_sections(SimpleNamespace()) if s.key == "enrolled_courses")
    assert enrolled.path == "/courses/enrolled?page=1&page_size=10"
