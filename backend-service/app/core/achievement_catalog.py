"""Achievements added with the 2026-12 badge set.

Thresholds follow docs/resources/badge-design-prompts.md (section C).
Every condition is measured from data the server already writes; see
``AchievementCheckerService``. Seeded by ``scripts/backfill_achievements.py``.
"""

from typing import Any

_REWARDS = {"common": (20, 10), "rare": (60, 30), "epic": (130, 65), "legendary": (300, 150)}
_COLORS = {"common": "#4CAF50", "rare": "#2196F3", "epic": "#9C27B0", "legendary": "#FF9800"}


def _achievement(
    slug: str,
    name: str,
    description: str,
    condition_type: str,
    value: int,
    category: str,
    rarity: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    xp, gems = _REWARDS[rarity]
    return {
        "slug": slug,
        "name": name,
        "description": description,
        "condition_type": condition_type,
        "condition_value": value,
        "condition_data": data,
        "category": category,
        "rarity": rarity,
        "xp_reward": xp,
        "gems_reward": gems,
        "badge_color": _COLORS[rarity],
        "is_hidden": False,
    }


def _window(*ranges: tuple[str, str]) -> dict[str, Any]:
    return {"windows": [list(r) for r in ranges]}


# Fixed future dates, so nobody unlocks a festival they studied through before it existed.
# ponytail: hand-listed through 2030 (Tet follows the lunar calendar); extend then.
_TET = _window(
    ("2027-02-03", "2027-02-12"), ("2028-01-23", "2028-02-01"),
    ("2029-02-10", "2029-02-19"), ("2030-01-30", "2030-02-08"),
)
_SUMMER = _window(*((f"{y}-06-01", f"{y}-08-31") for y in range(2027, 2031)))
_HALLOWEEN = _window(*((f"{y}-10-25", f"{y}-11-01") for y in range(2027, 2031)))


ACTIVITY_ACHIEVEMENTS: list[dict[str, Any]] = [
    _achievement("game_starter", "Game Starter", "Finish your first game.", "game_complete", 1, "games", "common"),
    _achievement("game_adept", "Game Adept", "Finish 25 games.", "game_complete", 25, "games", "rare"),
    _achievement("game_champion", "Game Champion", "Finish 100 games.", "game_complete", 100, "games", "epic"),
    _achievement("review_starter", "Review Starter", "Review 10 different words.", "vocab_reviewed", 10, "vocabulary", "common"),
    _achievement("review_keeper", "Review Keeper", "Review 100 different words.", "vocab_reviewed", 100, "vocabulary", "rare"),
    _achievement("news_starter", "News Starter", "Complete your first news quiz.", "news_quiz", 1, "news", "common"),
    _achievement("news_explorer", "News Explorer", "Complete 10 news quizzes.", "news_quiz", 10, "news", "rare"),
    _achievement("news_scholar", "News Scholar", "Complete 50 news quizzes.", "news_quiz", 50, "news", "epic"),
    _achievement("reading_starter", "Reading Starter", "Complete your first chapter quiz.", "chapter_quiz", 1, "reading", "common"),
    _achievement("reading_explorer", "Reading Explorer", "Complete 10 chapter quizzes.", "chapter_quiz", 10, "reading", "rare"),
    _achievement("reading_scholar", "Reading Scholar", "Complete 50 chapter quizzes.", "chapter_quiz", 50, "reading", "epic"),
    _achievement("mistake_reviewer", "Mistake Reviewer", "Review 10 of your mistakes.", "mistake_reviewed", 10, "milestone", "common"),
    _achievement("mistake_keeper", "Mistake Keeper", "Review 50 of your mistakes.", "mistake_reviewed", 50, "milestone", "rare"),
    _achievement("podcast_explorer", "Podcast Explorer", "Listen to 5 different podcast episodes.", "podcast_content", 5, "podcast", "rare"),
    _achievement("podcast_regular", "Podcast Regular", "Listen to 25 different podcast episodes.", "podcast_content", 25, "podcast", "rare"),
    _achievement("video_explorer", "Video Explorer", "Watch 5 different videos.", "video_content", 5, "video", "rare"),
    _achievement("video_regular", "Video Regular", "Watch 25 different videos.", "video_content", 25, "video", "rare"),
    _achievement("ielts_practice_starter", "IELTS Starter", "Get your first IELTS practice test graded.", "ielts_attempt", 1, "ielts", "common"),
    _achievement("ielts_practice_regular", "IELTS Regular", "Get 5 IELTS practice tests graded.", "ielts_attempt", 5, "ielts", "rare"),
    _achievement("ielts_practice_scholar", "IELTS Scholar", "Get 20 IELTS practice tests graded.", "ielts_attempt", 20, "ielts", "epic"),
    _achievement("cefr_a1", "Certified A1", "Be certified at CEFR level A1.", "certified_level", 1, "cefr", "common"),
    _achievement("cefr_a2", "Certified A2", "Be certified at CEFR level A2.", "certified_level", 2, "cefr", "common"),
    _achievement("cefr_b1", "Certified B1", "Be certified at CEFR level B1.", "certified_level", 3, "cefr", "rare"),
    _achievement("cefr_b2", "Certified B2", "Be certified at CEFR level B2.", "certified_level", 4, "cefr", "epic"),
    _achievement("cefr_c1", "Certified C1", "Be certified at CEFR level C1.", "certified_level", 5, "cefr", "epic"),
    _achievement("cefr_c2", "Certified C2", "Be certified at CEFR level C2.", "certified_level", 6, "cefr", "legendary"),
    _achievement("event_tet", "Lunar New Year Learner", "Study during the Lunar New Year.", "study_in_window", 1, "event", "rare", _TET),
    _achievement("event_summer", "Summer Learner", "Study during the summer (June to August).", "study_in_window", 1, "event", "rare", _SUMMER),
    _achievement("event_halloween", "Halloween Learner", "Study during Halloween week.", "study_in_window", 1, "event", "rare", _HALLOWEEN),
    _achievement("pronunciation_master", "Tireless Speaker", "Complete 500 voice practice attempts.", "voice_practice", 500, "voice", "legendary"),
]
