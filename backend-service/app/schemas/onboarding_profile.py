"""Validated shape of ``users.onboarding_profile``.

Every field is an enum, a slug or a bounded number so the stored JSON can be
read into a prompt without free text getting in.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SLUG_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,29}$"
ALLOWED_SKILLS = ("speaking", "listening", "reading", "writing")
ALLOWED_DAILY_MINUTES = (5, 10, 15, 20, 30, 45, 60)
MAX_INTERESTS = 5

Experience = Literal["new", "basic", "some", "fluent"]


class OnboardingProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1, le=1)
    interests: list[str] = Field(default_factory=list, max_length=MAX_INTERESTS)
    daily_minutes: Optional[int] = None
    reminder_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    priority_skills: list[str] = Field(default_factory=list, max_length=len(ALLOWED_SKILLS))
    experience: Optional[Experience] = None

    @field_validator("interests")
    @classmethod
    def _interests_are_slugs(cls, value: list[str]) -> list[str]:
        import re

        seen: list[str] = []
        for item in value:
            if not isinstance(item, str) or not re.fullmatch(SLUG_PATTERN, item):
                raise ValueError("interests must be short lowercase slugs")
            if item not in seen:
                seen.append(item)
        return seen

    @field_validator("daily_minutes")
    @classmethod
    def _minutes_allowed(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value not in ALLOWED_DAILY_MINUTES:
            raise ValueError(f"daily_minutes must be one of {ALLOWED_DAILY_MINUTES}")
        return value

    @field_validator("priority_skills")
    @classmethod
    def _skills_allowed(cls, value: list[str]) -> list[str]:
        unique: list[str] = []
        for item in value:
            if item not in ALLOWED_SKILLS:
                raise ValueError(f"priority_skills must be among {ALLOWED_SKILLS}")
            if item not in unique:
                unique.append(item)
        return unique
