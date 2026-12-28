"""Request and response models of the Lexi chat routes."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from api.models.schemas import MAX_CHAT_MESSAGE_CHARS


# ─── Request / Response Models ───────────────────────────────────────────────
class LexiChatRequest(BaseModel):
    """Request to chat with Lexi."""
    user_id: str = Field(default="demo_user", description="User identifier")
    session_id: Optional[str] = Field(default=None, description="Existing session ID")
    message: str = Field(..., min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS, description="User message text")
    input_type: str = Field(default="text", description="'text' or 'voice'")
    audio_base64: Optional[str] = Field(default=None, description="Base64 audio for STT")
    enable_tts: bool = Field(default=True, description="Generate TTS audio response")
    learner_level: str = Field(default="B1", description="CEFR level: A1-C2")
    native_language: str = Field(default="vi", description="ISO 639-1 code, e.g. vi/en/ja")
    story_context: Optional[str] = Field(default=None, max_length=4000, description="Story/adventure context")


class LexiCorrection(BaseModel):
    """A grammar/vocabulary correction."""
    error_span: str = ""
    correction: str = ""
    error_type: str = ""
    explanation: str = ""


class LexiSuggestedPractice(BaseModel):
    """A one-tap follow-up practice prompt tied to the concept behind the
    mistake just made (not a generic weak-spot scan)."""
    concept_id: str
    concept_title: str
    prompt: str


class LexiCourseSuggestion(BaseModel):
    """A real course row from the catalog, attached so the client renders a
    tappable card instead of a course name the model typed out."""
    course_id: str
    title: str
    level: Optional[str] = None
    description: Optional[str] = None
    thumbnail_url: Optional[str] = None
    total_lessons: int = 0
    estimated_duration: int = 0


class LexiChatResponse(BaseModel):
    """Structured response from Lexi."""
    success: bool = True
    session_id: str
    message_id: str
    lexi_response: str
    audio_base64: Optional[str] = None
    corrections: List[LexiCorrection] = []
    linked_concepts: List[str] = []
    concept_labels: Dict[str, str] = {}
    suggested_practice: Optional[LexiSuggestedPractice] = None
    suggested_courses: List[LexiCourseSuggestion] = []
    native_hint: Optional[str] = None
    scores: Optional[Dict[str, Any]] = None
    story_context: Optional[str] = None
    metadata: Dict[str, Any] = {}


class LexiSessionResponse(BaseModel):
    """Response for session creation."""
    success: bool = True
    session_id: str
    created_at: str
    persona: str = "lexi"


class LexiSessionRequest(BaseModel):
    """Request to create a Lexi session."""
    user_id: str = Field(default="demo_user", description="User identifier")


class LexiSessionRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class LexiSessionSummary(BaseModel):
    session_id: str
    user_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class LexiSessionListResponse(BaseModel):
    success: bool = True
    sessions: List[LexiSessionSummary] = []
