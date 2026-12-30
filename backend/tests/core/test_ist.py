from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.ist import format_ist


@pytest.mark.parametrize(
    ("at", "shown"),
    [
        (datetime(2026, 11, 20, 10, 4, 23, tzinfo=UTC), "20-Nov-2026 03:34:23 PM"),
        (datetime(2026, 11, 20, 18, 29, 59, tzinfo=UTC), "20-Nov-2026 11:59:59 PM"),
        (datetime(2026, 11, 20, 18, 30, tzinfo=UTC), "21-Nov-2026 12:00:00 AM"),
        (datetime(2026, 11, 20, 6, 30, tzinfo=UTC), "20-Nov-2026 12:00:00 PM"),
        (datetime(2026, 12, 31, 19, 0, 0, 999_999, tzinfo=UTC), "01-Jan-2027 12:30:00 AM"),
        (datetime(2026, 9, 5, 3, 0, tzinfo=UTC), "05-Sep-2026 08:30:00 AM"),
    ],
    ids=["afternoon", "last second of the day", "midnight", "noon", "new year", "september"],
)
def test_a_time_shows_in_ist_as_day_month_year_and_12_hour_clock(at: datetime, shown: str) -> None:
    assert format_ist(at) == shown


def test_the_same_instant_shows_the_same_whatever_zone_it_came_in() -> None:
    new_york = timezone(timedelta(hours=-5))

    assert (
        format_ist(datetime(2026, 11, 20, 5, 4, 23, tzinfo=new_york)) == "20-Nov-2026 03:34:23 PM"
    )


def test_a_time_without_a_zone_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ValueError, match="no time zone"):
        format_ist(datetime(2026, 11, 20, 10, 4, 23))
