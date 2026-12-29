"""The six CEFR levels, lowest first: the one definition every module imports."""

CEFR_LEVELS: tuple[str, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")
CEFR_LEVEL_SET: frozenset[str] = frozenset(CEFR_LEVELS)
# Label and colour shown beside graded content (books, news, podcasts).
CEFR_CATALOG: dict[str, dict[str, str]] = {
    "A1": {"label": "Beginner", "color": "#4CAF50"},
    "A2": {"label": "Elementary", "color": "#8BC34A"},
    "B1": {"label": "Intermediate", "color": "#FFC107"},
    "B2": {"label": "Upper Intermediate", "color": "#FF9800"},
    "C1": {"label": "Advanced", "color": "#FF5722"},
    "C2": {"label": "Proficiency", "color": "#9C27B0"},
}
CEFR_INDEX: dict[str, int] = {level: index for index, level in enumerate(CEFR_LEVELS)}
