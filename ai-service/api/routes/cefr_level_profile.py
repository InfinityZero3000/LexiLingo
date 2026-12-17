"""Internal endpoint: how a group of words spreads over CEFR levels.

Aggregates only. The word list is licensed for measurement, so the response never
carries a word or a word -> level pair.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Security, status
from pydantic import BaseModel, Field

from api.core.auth import verify_internal_admin_key
from api.services.cefr_lexicon import LEVELS, level_distribution

router = APIRouter(prefix="/api/v1/internal/cefr-profile")

MAX_WORDS_PER_GROUP = 5000
MAX_GROUPS = 400
MAX_TOTAL_WORDS = 60_000
MAX_OCCURRENCES = 1_000_000
# A group this small would let a caller read one word's level off its counts.
MIN_WORDS_PER_GROUP = 10


class ProfileRequest(BaseModel):
    groups: list[dict[str, int]] = Field(min_length=1, max_length=MAX_GROUPS)


class Distribution(BaseModel):
    counts: dict[str, int]
    unlisted: int


class ProfileResponse(BaseModel):
    levels: list[str]
    profiles: list[Distribution | None]
    total: Distribution


@router.post("", response_model=ProfileResponse, dependencies=[Security(verify_internal_admin_key)])
async def cefr_profile(body: ProfileRequest) -> ProfileResponse:
    if sum(len(group) for group in body.groups) > MAX_TOTAL_WORDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="too many words")
    for group in body.groups:
        if len(group) > MAX_WORDS_PER_GROUP:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="group too large")
        if any(not 0 < n <= MAX_OCCURRENCES for n in group.values()):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid occurrence count")

    profiles: list[Distribution | None] = []
    total = {level: 0 for level in LEVELS}
    total_unlisted = 0
    for group in body.groups:
        distribution = level_distribution(group)
        for level, n in distribution["counts"].items():
            total[level] += n
        total_unlisted += distribution["unlisted"]
        profiles.append(Distribution(**distribution) if len(group) >= MIN_WORDS_PER_GROUP else None)
    return ProfileResponse(
        levels=list(LEVELS), profiles=profiles, total=Distribution(counts=total, unlisted=total_unlisted)
    )
