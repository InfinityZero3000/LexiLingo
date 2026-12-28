"""Score Multiplier pays in XP, and stacks with Double XP only up to a ceiling."""

import pytest

from app.routes.game_sessions import MAX_COMBINED_ITEM_MULTIPLIER, combined_item_multiplier


@pytest.mark.parametrize(
    ("boost", "session", "expected"),
    [
        (1.0, {}, 1.0),
        (1.0, {"score_multiplier": 2}, 2.0),
        (2.0, {}, 2.0),
        (2.0, {"score_multiplier": 2}, MAX_COMBINED_ITEM_MULTIPLIER),
        (0.0, {"score_multiplier": None}, 1.0),
    ],
)
def test_combined_multiplier(boost, session, expected):
    assert combined_item_multiplier(boost, session) == expected
