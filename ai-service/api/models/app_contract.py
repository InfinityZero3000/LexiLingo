"""What released apps read from routes that build their answer as a dict.

CI compares these with the base branch (`backend-service/scripts/api_contract.py`), so a field an
app reads cannot vanish unnoticed. Extra keys pass through, and keys the route did not send stay
absent: declare a route with `**answers(Model)`.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict


class _Answer(BaseModel):
    model_config = ConfigDict(extra="allow")


def answers(model: Any) -> dict[str, Any]:
    return {"response_model": model, "response_model_exclude_unset": True}


def event_stream(done: type[BaseModel]) -> dict[str, Any]:
    """Documents a server-sent event route: one property per event name, its data as the value."""
    text = {"type": "string"}
    empty = {"type": "object"}
    events = {
        "thinking": empty,
        "heartbeat": empty,
        "chunk": {"type": "object", "properties": {"text": text}, "required": ["text"]},
        "done": {"$ref": f"#/components/schemas/{done.__name__}"},
        "error": {"type": "object", "properties": {"error": text}, "required": ["error"]},
    }
    return {"responses": {200: {"content": {"text/event-stream": {"schema": {"type": "object", "properties": events}}}}}}


class HistoryMessage(_Answer):
    id: str | None = None
    session_id: str | None = None
    role: str | None = None
    content: str | None = None
    timestamp: Any = None


class Pagination(_Answer):
    total_count: int
    returned: int
    has_more: bool
    next_cursor: str | None
    prev_cursor: str | None
    window_start_ts: str | None
    window_end_ts: str | None


class HistoryMetadata(_Answer):
    total_count: int
    has_messages: bool
    latest_cursor: str | None
    oldest_cursor: str | None
    latest_ts: str | None
    oldest_ts: str | None
    has_more: bool
    next_cursor: str | None
    prev_cursor: str | None
    window_start_ts: str | None
    window_end_ts: str | None


class TopicMessages(_Answer):
    messages: list[HistoryMessage]


class TopicMessagesPage(TopicMessages):
    pagination: Pagination


class TopicMessagesMetadata(_Answer):
    metadata: HistoryMetadata


class SessionAnswer(_Answer):
    success: bool
    session_id: str


class SessionMessages(SessionAnswer):
    messages: list[HistoryMessage]


class SessionMessagesPage(SessionMessages):
    pagination: Pagination


class SessionMessagesMetadata(SessionAnswer):
    metadata: HistoryMetadata


class RenamedSession(SessionAnswer):
    title: str


class ChatSession(_Answer):
    session_id: str | None = None
    title: str | None = None
    created_at: Any = None
    last_activity: Any = None


class TopicSession(ChatSession):
    story_id: str | None = None


class TopicCategories(_Answer):
    categories: list[Any]


class SuggestedReplies(_Answer):
    options: list[Any]


class VisualCard(_Answer):
    card: Any


class RememberedFacts(_Answer):
    facts: dict[str, str]


class ForgottenFacts(_Answer):
    success: bool
    deleted: Any


class ForgottenFact(_Answer):
    success: bool
    key: str


class Transcription(_Answer):
    success: bool
    text: str
    model: str


class PronunciationAssessment(_Answer):
    success: bool
    target_text: str
    overall_score: Any
    transcription: str
    phoneme_scores: dict[str, Any]
    errors: list[Any]
    duration_ms: Any


class VoiceTicket(_Answer):
    ticket: str
    expires_in: int


class Translation(_Answer):
    word: str
    translation: Any
    phonetic: Any
    part_of_speech: Any
