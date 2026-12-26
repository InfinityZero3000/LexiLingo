"""Read-only projection of a stored streak; historical counters stay untouched."""
from datetime import date


def effective_streak_days(
    current_streak: int | None,
    last_activity_date: date | None,
    *,
    today: date,
) -> int:
    """`today` is the learner's day and `last_activity_date` read through `LearnerClock.as_day`;
    `LearnerClock.streak_days` does both."""
    if last_activity_date is None:
        return 0
    days_since_activity = (today - last_activity_date).days
    return max(0, current_streak or 0) if days_since_activity in (0, 1) else 0
