"""A Spreadsheet cell's text read as the value its Column holds (ticket 46).

The drafter uses it to say which values calculations can't read, and the workbook to type each
cell, so the two always agree on what a formula or a total will see.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from app.artifacts.figures import figure_of
from app.artifacts.formulas import Formula
from app.artifacts.model import Column, ColumnType
from app.core.currencies import Currency
from app.core.dates import dates_in

type CellValue = int | float | date

CALCULATED_WITH = frozenset(
    {ColumnType.NUMBER, ColumnType.CURRENCY, ColumnType.PERCENTAGE, ColumnType.DATE}
)
"""The columns whose cells formulas and totals read as values, not text."""

_NOUNS = {
    ColumnType.NUMBER: "number",
    ColumnType.CURRENCY: "amount",
    ColumnType.PERCENTAGE: "percentage",
    ColumnType.DATE: "date",
}


def value_of(text: str, column: Column) -> CellValue | None:
    """`text` as the one value its column holds: a percentage as a fraction (0.125 for
    "12.5%"). None when it is empty, the column holds text, or it isn't a single value."""
    if not text:
        return None
    match column.type:
        case ColumnType.NUMBER | ColumnType.CURRENCY:
            figure = figure_of(text)
            return _number(figure.value) if figure and not figure.percent else None
        case ColumnType.PERCENTAGE:
            figure = figure_of(text)
            return _number(figure.value / 100) if figure else None
        case ColumnType.DATE:
            match dates_in(text):
                case [(written, date() as day)] if written == text.strip().rstrip("."):
                    return day
                case _:
                    return None
        case _:
            return None


def unreadable(text: str, column: Column) -> bool:
    """Whether calculations can't read this cell: a value in a column they read as values,
    that isn't one ("₹40 to 45 lakh", "about 10%"). Formulas over it fail; totals skip it."""
    return bool(text) and column.type in CALCULATED_WITH and value_of(text, column) is None


def missing(text: str, column: Column) -> bool:
    """Whether calculations would take this cell for zero though nothing was found for it."""
    return not text and column.type in CALCULATED_WITH


def single(column: Column) -> str:
    """What one value of a column calculations read is: "amount", "date"…"""
    return _NOUNS.get(column.type, "value")


def currencies_read(
    formula: Formula,
    row: Sequence[str],
    columns: Sequence[Column],
    formulas: Mapping[int, Formula],
) -> frozenset[Currency]:
    """The currencies of the amounts `formula` rests on in `row`, itself or through the other
    `formulas`."""
    found: set[Currency] = set()
    pending = list(formula.reads)
    seen: set[int] = set()
    while pending:
        at = pending.pop()
        if at in seen:
            continue
        seen.add(at)
        if at in formulas:
            pending += formulas[at].reads
        elif at < len(row) and columns[at].type is ColumnType.CURRENCY:
            figure = figure_of(row[at]) if row[at] else None
            if figure and figure.currency:
                found.add(figure.currency)
    return frozenset(found)


def _number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)
