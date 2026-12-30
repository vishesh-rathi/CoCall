"""Unsupported Figures: amounts, percentages and dates an Artifact states that none of its
sources do (ADR 0019). They are flagged, never dropped: the Artifact is a draft the Owner
reviews.

A figure is compared by value however it is written: "₹40 lakh" and "4,000,000", "12.50%" and
"12.5", "05-Dec-2026" and "5 December 2026". Plain counts ("3 options") aren't figures. A
percentage is only supported by a percentage: "30 users" doesn't back "30% off". An amount of
money may be backed by a bare number, as people say prices without a currency.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.artifacts.blocks import BOLD
from app.core.currencies import MONEY_WORD, Currency, currency_of
from app.core.dates import dates_in, days_in, without_dates
from app.core.figures import (
    AMOUNT,
    PERCENT,
    SCALE,
    amounts,
    canonical,
    in_digits,
    in_units,
    readings,
    scale_of,
)
from app.core.headed_figures import headed_amounts, states_percent

_HEADER_SCALE = re.compile(rf"(?<!\w)({SCALE})\s*\)?$", re.IGNORECASE)
_WHOLE_FIGURE = re.compile(rf"\(?(?P<sign>[-+\u2212])?\s*(?:{AMOUNT})\s*\)?", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Figure:
    """A spreadsheet cell's text read as the one figure it is."""

    value: Decimal
    """Scaled ("₹40 lakh" is 4000000); a percentage as written (12.5 for "12.5%")."""
    currency: Currency | None = None
    percent: bool = False


def figure_of(text: str, *, heading: str = "") -> Figure | None:
    """`text` as one figure if that is all it holds: "₹40 lakh", "12.5%", "-1,200", "(300)"
    (negative); None otherwise."""
    match = _WHOLE_FIGURE.fullmatch(text.strip())
    if match is None or match["number"].count(".") > 1:
        return None
    value = Decimal(in_units(match["number"], match["scale"]))
    # Charts may supply the unit once in the series heading, e.g. "Price (₹ lakh)".
    if heading and not match["scale"] and (unit := _HEADER_SCALE.search(heading)):
        value *= scale_of(unit[1])
    stripped = text.strip()
    if match["sign"] in {"-", "\u2212"} or (stripped.startswith("(") and stripped.endswith(")")):
        value = -value
    currency = match["currency"] or match["word"]
    return Figure(
        value=value,
        currency=currency_of(currency) if currency else None,
        percent=bool(match["percent"]),
    )


def unsupported_figure(text: str, known: "KnownFigures", *, heading: str = "") -> bool:
    """Whether a number cell's figure is one no source states. Text that isn't a figure is
    checked as text is."""
    figure = figure_of(text, heading=heading)
    if figure is None:
        return bool(unsupported(text, known))
    percent = figure.percent or states_percent(heading)
    return canonical(format(abs(figure.value), "f")) not in known.stating(percent=percent)


@dataclass(frozen=True, slots=True)
class KnownFigures:
    """Every value the sources state: each number at its full scale, those they state as
    percentages, and each date."""

    numbers: frozenset[str]
    dates: frozenset[date | str]
    percents: frozenset[str] = frozenset()

    def stating(self, *, percent: bool) -> frozenset[str]:
        """The numbers that may back a figure, a percentage or not."""
        return self.percents if percent else self.numbers

    @classmethod
    def of(cls, texts: Iterable[str], dates: Iterable[date] = ()) -> "KnownFigures":
        """`dates`: those the sources imply without writing them, such as the day of the call.
        A day said without its year ("by 12 December") is known in the year of any of `dates`
        and the one after, as a call in December may plan for January."""
        implied = set(dates)
        years = {day.year for day in implied} | {day.year + 1 for day in implied}
        numbers: set[str] = set()
        percents: set[str] = set()
        known_dates: set[date | str] = set(implied)
        for text in texts:
            for _, value in dates_in(text):
                known_dates.add(value)
            for month, day in days_in(text):
                known_dates.update(_calendar(year, month, day) for year in years)
            numbers.update(amount.value for amount in amounts(without_dates(text)))
            percents.update(_percentages(text))
        return cls(frozenset(numbers), frozenset(known_dates), frozenset(percents))


def _percentages(text: str) -> Iterator[str]:
    """Each value `text` states as a percentage: said in words, as either end of a range, or
    under a heading that makes it one."""
    for reading in readings(in_digits(without_dates(text))):
        yield from (a.value for a in (*reading.meant, *reading.written) if a.percent)
    yield from (a.value for a in headed_amounts(text) if a.percent)


def _calendar(year: int, month: int, day: int) -> date | str:
    try:
        return date(year, month, day)
    except ValueError:
        return ""  # 30 February: no day, so nothing is known.


def unsupported(text: str, known: KnownFigures) -> list[str]:
    """The figures in `text` that `known` doesn't hold, as written, in order. A figure is read
    through any **bold** around it."""
    text = text.replace(BOLD, "")
    return [
        *(written for written, value in dates_in(text) if value not in known.dates),
        *(
            amount.written
            for amount in amounts(without_dates(text))
            if (amount.money or amount.scale or amount.percent)
            and amount.value not in known.stating(percent=amount.percent)
        ),
    ]


def finder(flagged: Iterable[str]) -> re.Pattern[str] | None:
    """Finds each of the `flagged` figures where it stands whole: a flagged "₹5" isn't in
    "₹50 lakh" or "₹5 lakh", nor "12" in "1,125". None if nothing is flagged."""
    wanted = sorted({figure for figure in flagged if figure}, key=len, reverse=True)
    if not wanted:
        return None
    return re.compile(
        rf"(?<![\w.,])(?:{'|'.join(map(re.escape, wanted))})"
        rf"(?!\w|[.,]\d|\s*(?:{SCALE}|{PERCENT}|{MONEY_WORD}))",
        re.IGNORECASE,
    )


def held(flagged: Iterable[str], texts: Iterable[str]) -> tuple[str, ...]:
    """Those of the `flagged` figures that stand somewhere in `texts`."""
    shown = [text.replace(BOLD, "") for text in texts]
    return tuple(
        figure
        for figure in flagged
        if (pattern := finder([figure])) and any(map(pattern.search, shown))
    )
