"""The leaderboard week: Monday 00:00 UTC to the next Monday.

Every writer and reader of LeaderboardEntry.week_start must use this. Three
places computed it on their own; any one drifting gives a learner two rows for
one week, and the weekly board then splits their XP between them.
"""

from datetime import datetime, timedelta, timezone

WEEK = timedelta(days=7)


def week_start_of(moment: datetime) -> datetime:
    """Monday 00:00 UTC of the week holding `moment` (a naive moment is read as UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    return (moment - timedelta(days=moment.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def week_range_of(moment: datetime) -> tuple[datetime, datetime]:
    start = week_start_of(moment)
    return start, start + WEEK
