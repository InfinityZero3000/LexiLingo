"""Read-only projection of a stored streak; historical counters stay untouched."""
from datetime import date, datetime, timezone


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


def effective_streak_days(
    current_streak: int | None,
    last_activity_date: date | None,
    *,
    today: date | None = None,
) -> int:
    if last_activity_date is None:
        return 0
    days_since_activity = ((today or utc_today()) - last_activity_date).days
    return max(0, current_streak or 0) if days_since_activity in (0, 1) else 0
