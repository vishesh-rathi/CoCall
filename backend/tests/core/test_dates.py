"""Days and times read one way however they are said."""

import pytest

from app.core.dates import dates_in, days_in, dropping, lone_days_in, times_in


@pytest.mark.parametrize(
    ("text", "time"),
    [
        ("at 3:30 PM", (3, 30)),
        ("at 15:30", (3, 30)),
        ("3.30 pm", (3, 30)),
        ("half past three", (3, 30)),
        ("साढ़े तीन बजे", (3, 30)),
        ("sadhe 3 baje", (3, 30)),
        ("quarter to four", (3, 45)),
        ("3 बजे", (3, 0)),
        ("teen baje", (3, 0)),
        ("12:05 AM", (0, 5)),
    ],
)
def test_a_time_is_read_one_way_however_it_is_said(text: str, time: tuple[int, int]) -> None:
    assert time in times_in(text)


@pytest.mark.parametrize("text", ["3.30 lakh", "three seats", "version 1.29.3", "30 days"])
def test_a_number_that_is_no_time_is_none(text: str) -> None:
    assert times_in(text) == set()


def test_a_day_without_its_month_is_told_from_one_with_it() -> None:
    assert lone_days_in("by the 20th, or 21 तारीख, not 5th December") == {20, 21}
    assert days_in("by the 20th, or 5th December") == [(12, 5)]
    assert days_in("5th December 2026") == []
    assert len(dates_in("5th December 2026")) == 1


def test_only_the_days_and_times_asked_for_are_dropped() -> None:
    left = dropping(
        "05-Dec-2026 at 3:30 PM or 6 December at 4:30 PM",
        dates=lambda _: True,
        days=lambda _: False,
        times=lambda time: time == (3, 30),
    )

    assert left.split() == ["at", "or", "6", "December", "at", "4:30", "PM"]
