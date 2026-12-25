"""The six CEFR levels, lowest first: the one definition every module imports."""

CEFR_LEVELS: tuple[str, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")
CEFR_LEVEL_SET: frozenset[str] = frozenset(CEFR_LEVELS)
CEFR_INDEX: dict[str, int] = {level: index for index, level in enumerate(CEFR_LEVELS)}
