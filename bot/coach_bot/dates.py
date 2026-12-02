"""Which day a journal message is about."""

from __future__ import annotations

from datetime import date, datetime, timedelta


def entry_date(local_ts: datetime, cutoff_hour: int = 5, applies_to: str = "today") -> date:
    """`local_ts` must already be in the user's timezone.

    Before `cutoff_hour` the message belongs to the previous day: "4 beers" sent at 01:30
    on Saturday is about Friday. `applies_to='yesterday'` (the message says so itself)
    moves it one more day back.
    """
    day = local_ts.date()
    if local_ts.hour < cutoff_hour:
        day -= timedelta(days=1)
    if applies_to == "yesterday":
        day -= timedelta(days=1)
    return day
