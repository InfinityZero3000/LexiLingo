"""Request and response schemas for persisted game sessions."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class GameAnswerSubmission(BaseModel):
    id: str = Field(..., min_length=1, max_length=100)
    answer: str = Field(default="", max_length=500)


class GameAttemptRequest(BaseModel):
    attempt_id: UUID | None = None
    item_id: str = Field(..., max_length=100)
    # A word, a match, an option, or (hangman) one letter.
    answer: str = Field("", max_length=500)


class GameItemRequest(BaseModel):
    item_id: str = Field(..., max_length=100)


class HangmanHintRequest(BaseModel):
    item_id: str = Field(..., max_length=100)
    level: int = Field(..., ge=2, le=3)


class GameSessionCompleteRequest(BaseModel):
    # Accepted from every app version, never read or stored: answers were graded as they came in.
    answers: list[GameAnswerSubmission] = Field(default_factory=list)
    client_duration_seconds: int | None = Field(default=None, ge=0, le=86400)
    hints_used: int = Field(default=0, ge=0, le=20)
    rescued_ids: list[str] = Field(default_factory=list, max_length=200)


class GameSessionCompleteResponse(BaseModel):
    session_id: str
    game_type: str
    score: int
    correct_count: int
    total_count: int
    raw_xp: int
    penalties: int
    base_xp: int
    xp_awarded: int
    bonus_gems_awarded: int = 0
    award_status: str
    duration_seconds: int
    rescued_count: int = 0
    # XP not paid because the same word or question was rewarded in the last 24 h.
    xp_reduced_by_repeats: int = 0
    xp_result: dict[str, Any] | None = None
