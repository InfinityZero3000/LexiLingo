"""One leaderboard week everywhere: Monday 00:00 UTC to the next Monday."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.weeks import week_range_of, week_start_of
from app.crud.gamification import LeaderboardCRUD

UTC = timezone.utc
MONDAY = datetime(2026, 12, 21, tzinfo=UTC)


@pytest.mark.parametrize(
    ("moment", "start"),
    [
        (MONDAY, MONDAY),
        (MONDAY + timedelta(days=6, hours=23, minutes=59, seconds=59), MONDAY),
        (MONDAY + timedelta(days=7), MONDAY + timedelta(days=7)),
        (MONDAY - timedelta(microseconds=1), MONDAY - timedelta(days=7)),
        # 06:30 Monday in Hanoi is still Sunday in UTC: the board runs on UTC.
        (datetime(2026, 12, 28, 6, 30, tzinfo=timezone(timedelta(hours=7))), MONDAY),
        # A naive moment is read as UTC.
        (datetime(2026, 12, 23, 12, 0), MONDAY),
    ],
)
def test_week_starts_on_monday_utc(moment: datetime, start: datetime) -> None:
    assert week_start_of(moment) == start
    assert week_range_of(moment) == (start, start + timedelta(days=7))


def test_the_leaderboard_crud_uses_the_same_week() -> None:
    start, end = LeaderboardCRUD.get_current_week_range()
    assert (start, end) == week_range_of(datetime.now(UTC))
