"""The amounts a document states with their unit given once, away from the number: a column headed
"Price (₹ lakh)", a row labelled "Discount %", a table under "All figures in ₹ crore". There a
bare 40 is ₹40 lakh, or 40%; anywhere else it is only 40."""

import csv
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.currencies import CURRENCY
from app.core.figures import (
    NUMBER,
    PERCENT,
    SCALE,
    Amount,
    canonical,
    scale_of,
)

_MAX_HEADING_CHARS = 80
_SCALE_AT_END = re.compile(
    rf"(?:(?P<scale>{SCALE})|(?P<plural>thousand|million|billion)s"
    rf"|(?<=[₹$€£\s]){CURRENCY}\s*(?P<letter>[lmb]))\s*\)?\s*[:.]?$",
    re.IGNORECASE,
)
_PERCENT_AT_EDGE = re.compile(
    rf"^\s*{PERCENT}|(?:{PERCENT}|percentage)\s*\)?\s*[:.]?$", re.IGNORECASE
)
_ENDS_IN_NUMBER = re.compile(r"\d\s*$")
_INTRODUCES_UNIT = re.compile(rf"(?:\bin\b|\(|{CURRENCY})[^()]*$", re.IGNORECASE)
_BARE = re.compile(rf"\(?\s*(?:{CURRENCY})?\s*({NUMBER})\s*\)?", re.IGNORECASE)
_BARE_AT_END = re.compile(rf"(?<![\w.,])({NUMBER})\s*$")
_YEAR = re.compile(r"(?:19|20)\d{2}")


@dataclass(frozen=True, slots=True)
class _Unit:
    scale: int | None = None
    """None for a percentage."""

    def of(self, number: str) -> Amount | None:
        value = canonical(number)
        if value.count(".") > 1:
            return None  # A version, not a figure.
        if self.scale is None:
            return Amount(number, value, value, money=False, scale=None, percent=True)
        scaled = canonical(format(Decimal(value) * self.scale, "f"))
        return Amount(number, value, scaled, money=False, scale=self.scale, percent=False)


@dataclass(slots=True)
class _Headings:
    """The units in force at a line of the document."""

    columns: dict[int, _Unit] = field(default_factory=dict[int, _Unit])
    everywhere: _Unit | None = None
    used: bool = False
    """Whether `everywhere` has given a number its unit: a blank line then ends its reach."""

    def forget(self, *, heading: bool) -> None:
        self.columns = {}
        if heading or self.used:
            self.everywhere, self.used = None, False


def headed_amounts(text: str) -> Iterator[Amount]:
    """Each bare number of `text` that a heading, column or row label gives a scale or a percent
    sign, as the amount it states."""
    headings = _Headings()
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            headings.forget(heading=bool(line.strip()))
        cells = _cells(line)
        if len(cells) > 1:
            yield from _in_row(cells, headings)
        elif (unit := _heading_unit(line)) is not None:
            headings.columns, headings.everywhere, headings.used = {}, unit, False
        elif headings.everywhere and (number := _BARE_AT_END.search(line)):
            yield from _stated(headings.everywhere, number[1], headings)


def _cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        return [cell.strip() for cell in stripped.strip("|").split("|")]
    if "\t" in stripped:
        return [cell.strip() for cell in line.split("\t")]
    try:
        return [cell.strip() for row in csv.reader([line]) for cell in row]
    except csv.Error:
        return [stripped]


def _in_row(cells: list[str], headings: _Headings) -> Iterator[Amount]:
    units = {at: unit for at, cell in enumerate(cells) if (unit := _unit_of(cell)) is not None}
    if units and not any(_figure(cell) for cell in cells):
        # Only the corner names a unit ("₹ crore, FY25, FY26"): it is the whole table's.
        whole_table = units.get(0) if len(units) == 1 else None
        headings.columns = dict.fromkeys(range(len(cells)), whole_table) if whole_table else units
        return
    for at, cell in enumerate(cells):
        unit = units.get(0) or headings.columns.get(at) or headings.everywhere
        if unit is not None and (number := _figure(cell)):
            yield from _stated(unit, number, headings)


def _stated(unit: _Unit, number: str, headings: _Headings) -> Iterator[Amount]:
    headings.used = headings.used or unit is headings.everywhere
    amount = unit.of(number)
    if amount is not None:
        yield amount


def states_percent(heading: str) -> bool:
    """Whether a column or row headed so holds percentages: "Discount (%)"."""
    unit = _unit_of(heading)
    return unit is not None and unit.scale is None


def _figure(cell: str) -> str | None:
    """The bare number that is all of `cell`; a year heads a column rather than fills it."""
    match = _BARE.fullmatch(cell)
    return match[1] if match and not _YEAR.fullmatch(match[1]) else None


def _unit_of(cell: str) -> _Unit | None:
    """The unit a column or row label gives its numbers: "Price (₹ lakh)", "Discount %"."""
    if len(cell) > _MAX_HEADING_CHARS:
        return None
    match = _SCALE_AT_END.search(cell)
    if match and not _ENDS_IN_NUMBER.search(cell[: match.start()]):
        return _Unit(scale_of(match["scale"] or match["plural"] or match["letter"]))
    match = _PERCENT_AT_EDGE.search(cell)
    if match and not _ENDS_IN_NUMBER.search(cell[: match.start()]):
        return _Unit()
    return None


def _heading_unit(line: str) -> _Unit | None:
    """The unit a line of its own gives what follows: "All figures in ₹ crore", "Price (₹ lakh)".
    A sentence that merely ends in a scale word ("we saved lakhs") gives none."""
    match = _SCALE_AT_END.search(line.strip())
    if match is None or not _INTRODUCES_UNIT.search(line.strip()[: match.start() + 1]):
        return None
    return _unit_of(line.strip())
