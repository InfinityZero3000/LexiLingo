"""Routes a released app calls say what they answer, so CI notices when a field goes."""

import json

from api.main import app
from api.models.app_contract import SessionMessagesPage
from api.models.story_schemas import TopicChatResponse
from api.services.lexi_chat_schemas import LexiChatResponse

# Operations with no declared answer, and why that is fine.
UNDECLARED = {
    "/api/v1/voice/ready": "status only",
    "/api/v1/tts/synthesize": "audio bytes",
    "/api/v1/topics/llm/health": "status only",
    "/api/v1/lexi/health": "status only",
    "/api/v1/ai/warmup": "admin key",
    "/api/v1/warmup": "admin key",
    "/warmup": "admin key",
    "/health": "status only",
    "/live": "status only",
    "/": "service name",
}
# Called by the backend, the admin site or partners, never by the app.
NOT_THE_APP = (
    "/api/v1/internal/", "/api/v1/integrations/", "/api/v1/admin/", "/api/v1/ollama/", "/api/v1/ai/monitoring/",
    "/api/v1/ai/interactions", "/api/v1/ai/analytics/", "/api/v1/ai/trace-cag/",
)


def _shape(schema: dict) -> bool:
    if "$ref" in schema:
        return True
    return bool(schema.get("properties")) or ("items" in schema and _shape(schema["items"]))


def test_every_answer_the_app_reads_is_declared():
    undeclared = set()
    for path, operations in app.openapi()["paths"].items():
        if path.startswith(NOT_THE_APP):
            continue
        for operation in operations.values():
            response = next((r for code, r in operation["responses"].items() if code.startswith("2")), {})
            content = response.get("content")
            if content and not any(_shape(kind.get("schema", {})) for kind in content.values()):
                undeclared.add(path)
    assert undeclared == set(UNDECLARED), "declare the answer with api/models/app_contract.py"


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
