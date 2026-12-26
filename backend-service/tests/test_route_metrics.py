"""Prometheus must name every API by its route template, or no route can be told apart."""

import re

from prometheus_fastapi_instrumentator.routing import get_route_name
from starlette.requests import Request

from app.main import app


def _route_name(method: str, path: str) -> str | None:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "root_path": "",
        "headers": [],
        "app": app,
    }
    return get_route_name(Request(scope), should_include_root_path=False)


def test_every_documented_route_has_a_metrics_name() -> None:
    paths = app.openapi()["paths"]
    assert len(paths) > 100

    unnamed = [
        f"{method.upper()} {path}"
        for path, operations in paths.items()
        for method in operations
        if _route_name(method.upper(), re.sub(r"\{[^}]+\}", "1", path)) is None
    ]
    assert unnamed == []


def test_a_path_parameter_is_reported_as_its_template() -> None:
    lesson = "/api/v1/learning/lessons/{lesson_id}/start"
    path = lesson.replace("{lesson_id}", "8c1f")
    assert _route_name("POST", path) == lesson


def test_an_unknown_path_has_no_name() -> None:
    assert _route_name("GET", "/no/such/page") is None
