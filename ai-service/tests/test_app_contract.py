"""Routes a released app calls say what they answer, so CI notices when a field goes."""

import json

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from api.main import app
from api.models.app_contract import HistoryMessage, SessionMessagesPage
from api.models.story_schemas import TopicChatResponse
from api.routes.chat import _serialize_chat_message
from api.routes.lexi_chat import _serialize_lexi_message
from api.routes.topic_chat import _serialize_topic_message
from api.services.lexi_chat_schemas import LexiChatResponse

# Operations with no declared answer, and why that is fine.
UNDECLARED = {
    "GET /api/v1/voice/ready": "status only",
    "POST /api/v1/tts/synthesize": "audio bytes",
    "GET /api/v1/topics/llm/health": "status only",
    "GET /api/v1/lexi/health": "status only",
    "GET /api/v1/ai/warmup": "admin key",
    "POST /api/v1/ai/warmup": "admin key",
    "GET /api/v1/warmup": "admin key",
    "POST /api/v1/warmup": "admin key",
    "GET /warmup": "admin key",
    "POST /warmup": "admin key",
    "GET /health": "status only",
    "GET /live": "status only",
    "GET /": "service name",
}
# Called by the backend, the admin site or partners, never by the app.
NOT_THE_APP = (
    "/api/v1/internal/", "/api/v1/integrations/", "/api/v1/admin/", "/api/v1/ollama/", "/api/v1/ai/monitoring/",
    "/api/v1/ai/interactions", "/api/v1/ai/analytics/", "/api/v1/ai/trace-cag/",
)


def _shape(schema: dict, known: dict) -> bool:
    if "$ref" in schema:
        return _shape(known[schema["$ref"].rsplit("/", 1)[1]], known)
    return bool(schema.get("properties")) or ("items" in schema and _shape(schema["items"], known))


def _undeclared(app: FastAPI) -> set[str]:
    document = app.openapi()
    known = document.get("components", {}).get("schemas", {})
    found = set()
    for path, operations in document["paths"].items():
        if path.startswith(NOT_THE_APP):
            continue
        for method, operation in operations.items():
            code, response = next(
                ((c, r) for c, r in operation["responses"].items() if c.startswith("2")), ("", {})
            )
            content = response.get("content", {})
            if code != "204" and not any(_shape(kind.get("schema", {}), known) for kind in content.values()):
                found.add(f"{method.upper()} {path}")
    return found


def test_every_answer_the_app_reads_is_declared():
    assert _undeclared(app) == set(UNDECLARED), "declare the answer with api/models/app_contract.py"


def test_the_check_notices_every_way_to_leave_an_answer_open():
    class Empty(BaseModel):
        pass

    other = FastAPI()
    other.get("/plain")(lambda: {})
    other.get("/empty", response_model=Empty)(lambda: {})
    other.get("/stream", response_class=StreamingResponse)(lambda: None)
    other.get("/declared", response_model=SessionMessagesPage)(lambda: {})
    assert _undeclared(other) == {"GET /plain", "GET /empty", "GET /stream"}


@pytest.mark.parametrize(
    "serialize", [_serialize_chat_message, _serialize_lexi_message, _serialize_topic_message]
)
def test_a_message_carries_every_declared_field(serialize):
    """The model lets an old stored message miss a field; the code that builds one may not."""
    assert set(HistoryMessage.model_fields) <= set(serialize({}))


def test_the_done_event_refers_to_a_known_schema():
    text = json.dumps(app.openapi()["components"]["schemas"])
    for model in (LexiChatResponse, TopicChatResponse, SessionMessagesPage):
        assert f'"{model.__name__}"' in text


def test_extra_keys_pass_and_missing_ones_stay_absent():
    page = {
        "success": True, "session_id": "s", "messages": [{"id": "m", "audio": "x"}],
        "pagination": dict.fromkeys(
            ("next_cursor", "prev_cursor", "window_start_ts", "window_end_ts"), None
        ) | {"total_count": 1, "returned": 1, "has_more": False},
    }
    assert SessionMessagesPage(**page).model_dump(exclude_unset=True) == page
