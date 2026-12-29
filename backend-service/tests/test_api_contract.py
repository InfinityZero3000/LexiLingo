import copy

import pytest

from scripts.api_contract import Contract, allowed_breaks, main

DOCUMENT = {
    "paths": {
        "/items": {
            "post": {
                "parameters": [{"in": "query", "name": "page", "required": False, "schema": {"type": "integer"}}],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/In"}}},
                },
                "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Out"}}}}},
            }
        },
        "/api/v1/internal/x": {"get": {"responses": {"200": {}}}},
    },
    "components": {
        "schemas": {
            "In": {
                "type": "object",
                "required": ["name"],
                "properties": {"name": {"type": "string"}, "kind": {"type": "string", "enum": ["a", "b"]}},
            },
            "Out": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "score": {"type": "number"},
                    "children": {"type": "array", "items": {"$ref": "#/components/schemas/Out"}},
                },
            },
        }
    },
}
NAME = "POST /items"


def _breaks(change) -> set[str]:
    new = copy.deepcopy(DOCUMENT)
    change(new, new["paths"]["/items"]["post"], new["components"]["schemas"])
    return Contract(DOCUMENT, new).compare()


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d, op, s: d["paths"].pop("/items"), f"{NAME}: endpoint removed"),
        (lambda d, op, s: s["Out"]["properties"].pop("id"), f"{NAME}: response.id removed"),
        (
            lambda d, op, s: s["Out"]["properties"].update(id={"anyOf": [{"type": "string"}, {"type": "null"}]}),
            f"{NAME}: response.id can now be null",
        ),
        (lambda d, op, s: s["In"]["required"].append("kind"), f"{NAME}: request.kind became required"),
        (lambda d, op, s: s["In"]["properties"]["kind"].update(enum=["a"]), f"{NAME}: request.kind no longer accepts b"),
        (
            lambda d, op, s: s["In"]["properties"].update(name={"type": "integer"}),
            f"{NAME}: request.name no longer accepts string",
        ),
        (lambda d, op, s: op["parameters"][0].update(required=True), f"{NAME}: query parameter 'page' became required"),
    ],
)
def test_changes_that_break_a_released_app(change, expected):
    assert expected in _breaks(change)


@pytest.mark.parametrize(
    "change",
    [
        lambda d, op, s: None,
        lambda d, op, s: d["paths"].pop("/api/v1/internal/x"),
        lambda d, op, s: d["paths"].update({"/new": {"get": {"responses": {}}}}),
        lambda d, op, s: s["Out"]["properties"].update(extra={"type": "string"}),
        lambda d, op, s: s["Out"]["properties"].update(score={"type": "integer"}),
        lambda d, op, s: s["In"]["properties"].update(note={"type": "string"}),
        lambda d, op, s: s["In"]["properties"]["kind"].update(enum=["a", "b", "c"]),
        lambda d, op, s: s["In"]["properties"].update(name={"anyOf": [{"type": "string"}, {"type": "null"}]}),
        lambda d, op, s: s["In"].pop("required"),
    ],
)
def test_changes_a_released_app_does_not_notice(change):
    assert _breaks(change) == set()


def test_allowed_lines_carry_a_reason_that_is_not_part_of_the_match():
    text = "# heading\n\nGET /x: endpoint removed  # no app version calls it\n"
    assert allowed_breaks(text) == {"GET /x: endpoint removed"}


def test_dump_reads_whichever_app_it_is_given(tmp_path, monkeypatch):
    """CI runs the same check on ai-service, which released apps call directly."""
    (tmp_path / "other_service.py").write_text("class App:\n    openapi = staticmethod(lambda: {'paths': {'/x': {}}})\n\napp = App()\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert main(["dump", str(tmp_path / "out.json"), "--app", "other_service:app"]) == 0
    assert "/x" in (tmp_path / "out.json").read_text()
