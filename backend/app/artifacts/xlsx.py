"""A Spreadsheet Version laid out as an XLSX workbook (ADR 0019).

The first sheet is the table: a title block, the requester's columns as a frozen, filterable
header (each column's description in its note), values typed and formatted by column, Enum and
Yes/No columns as dropdowns, computed columns as live formulas, and a totals row that follows the
filter. Unsupported Figures are highlighted in amber with a note. The About sheet says what each
row is, how each column is filled, the notes, the sources and the AI note every export carries.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.worksheet import Worksheet

from app.artifacts.blocks import Block, BlockKind, Total
from app.artifacts.cells import currencies_read, missing, single, unreadable, value_of
from app.artifacts.drafting import Draft
from app.artifacts.figures import figure_of, finder
from app.artifacts.formulas import Formula, parse
from app.artifacts.house_style import (
    AI_NOTE,
    FONT,
    INTERNAL_WARNING,
    SOURCES_HEADING,
    byline,
    source_lines,
)
from app.artifacts.model import Artifact, Column, ColumnType, Source
from app.core.currencies import Currency

UNSUPPORTED_COMMENT = "⚠ Not found in the call or Materials. Check it before you rely on it."
COMMENT_AUTHOR = "CoCall"
TOTAL_LABEL = "Total"
HEADER_ROW = 4
"""The table's header row, under the title, the byline and the Internal warning."""

_INK = "1F232B"
_ACCENT = "1F3A5F"
_MUTED = "5B6472"
_WARNING = "B45309"
_WHITE = "FFFFFF"
_BAND = "F5F7FA"
_TOTAL_FILL = "E9EEF5"
_FLAG_FILL = "FDF1D8"
_RULE = "D5DCE6"

_SUBTOTAL = {
    Total.SUM: 109,
    Total.AVERAGE: 101,
    Total.MIN: 105,
    Total.MAX: 104,
    Total.COUNT: 103,
}
"""SUBTOTAL's codes that leave out rows hidden by the filter."""
_DATE_FORMAT = "d mmm yyyy"
_WHOLE = "#,##0"
_DECIMAL = "#,##0.00"
_LAKHS = "[>=10000000]{0}##\\,##\\,##\\,##0.00;[>=100000]{0}##\\,##\\,##0.00;{0}#,##0.00"
"""An amount grouped in lakhs and crores, as "₹40,00,000.00": Excel formats allow two
conditions, so from 100 crore the leading digits run together."""
_TYPE_LABELS = {
    ColumnType.TEXT: "Text",
    ColumnType.NUMBER: "Number",
    ColumnType.CURRENCY: "Currency",
    ColumnType.PERCENTAGE: "Percentage",
    ColumnType.DATE: "Date",
    ColumnType.BOOLEAN: "Yes / No",
    ColumnType.ENUM: "Enum",
}
_MIN_WIDTH, _MAX_WIDTH = 10, 48
_SHEET_NAME_CHARS = 31
_CELL_CHARS = 32_767
"""Excel's limit on a cell's text."""
_TAKEN_SHEET_NAMES = frozenset({"about", "lists", "history"})
"""Our other sheets' names, and the one Excel reserves for itself."""
_FORBIDDEN_IN_SHEET_NAMES = str.maketrans({c: " " for c in "[]:*?/\\'"})


def to_xlsx(artifact: Artifact, draft: Draft, meeting: str) -> bytes:
    workbook = Workbook()
    workbook.properties.title = _clean(draft.title)
    workbook.properties.subject = _clean(meeting)
    workbook.properties.creator = COMMENT_AUTHOR
    sheet = workbook.active
    assert sheet is not None
    table = next((b for b in draft.blocks if b.kind is BlockKind.SHEET), None)
    notes = next((b for b in draft.blocks if b.kind is BlockKind.BULLETS), None)
    sheet.title = sheet_name(draft.title)
    by = byline(artifact, meeting, draft)
    _title_block(sheet, artifact, draft, " · ".join(p for p in (draft.subtitle, by) if p))
    sheet.row_dimensions[1].height = 26
    sheet.sheet_properties.tabColor = _ACCENT
    about = workbook.create_sheet("About")
    if table is not None:
        _table(workbook, sheet, artifact.request.columns, table)
    _title_block(about, artifact, draft, by)
    _about(about, artifact, draft, table, notes)
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def sheet_name(title: str) -> str:
    """A worksheet name Excel accepts: at most 31 characters, none of []:*?/\\'."""
    name = " ".join(_clean(title).translate(_FORBIDDEN_IN_SHEET_NAMES).split())
    name = name[:_SHEET_NAME_CHARS].strip() or "Sheet"
    if name.casefold() in _TAKEN_SHEET_NAMES:
        return f"{name} table"
    return name


def _title_block(sheet: Worksheet, artifact: Artifact, draft: Draft, line: str) -> None:
    """The title, `line` under it and, when they were ticked, the Internal warning; the title
    block's Unsupported Figures highlighted."""
    title = _write(sheet, 1, 1, draft.title, size=16, bold=True, color=_ACCENT)
    under = _write(sheet, 2, 1, line, color=_MUTED)
    if (flagged := finder(draft.unsupported_in_heading)) is not None:
        for cell in (title, under):
            if found := flagged.findall(str(cell.value)):
                cell.fill = PatternFill("solid", start_color=_FLAG_FILL)
                why = f"{UNSUPPORTED_COMMENT} ({', '.join(found)})"
                cell.comment = _comment(why, width=220)
    if Source.INTERNAL in artifact.request.sources:
        _write(sheet, 3, 1, INTERNAL_WARNING, bold=True, color=_WARNING)
    sheet.sheet_view.showGridLines = False


def _table(workbook: Workbook, sheet: Worksheet, columns: Sequence[Column], table: Block) -> None:
    header, *rows = table.rows
    names = list(header)
    shown = columns[: len(names)]
    body = _Body(
        columns,
        formulas={
            at: parse(written, names, own=at)
            for at, written in enumerate(table.formulas)
            if written and at < len(names)
        },
        currency=_currency(rows, columns),
        whole=[_all_whole(rows, at, column) for at, column in enumerate(columns)],
        unsupported=table.unsupported,
        flagged=finder(table.unsupported),
        first=HEADER_ROW + 1,
        last=HEADER_ROW + max(len(rows), 1),
    )
    _header_row(sheet, names, shown)
    for offset, row in enumerate(rows):
        body.lay_row(sheet, body.first + offset, row, len(shown), band=offset % 2 == 1)
    if not rows:
        nothing = "No rows: the sources hold nothing for this sheet."
        _write(sheet, body.first, 1, nothing, italic=True, color=_MUTED)
    elif any(table.totals):
        _totals(sheet, columns, table.totals, body.formats(), first=body.first, last=body.last)
    computed = set(body.formulas)
    _dropdowns(workbook, sheet, columns, computed, first=body.first, last=body.last)
    _set_widths(sheet, names, shown, rows, computed)
    _set_up_page(sheet, len(names), body.first, body.last if rows else None)


def _header_row(sheet: Worksheet, names: Sequence[str], columns: Sequence[Column]) -> None:
    for at, (name, column) in enumerate(zip(names, columns, strict=False)):
        cell = _write(sheet, HEADER_ROW, at + 1, name, size=11, bold=True, color=_WHITE)
        cell.fill = PatternFill("solid", start_color=_ACCENT)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if column.description:
            cell.comment = _comment(column.description, width=260)
    sheet.row_dimensions[HEADER_ROW].height = 30


def _set_widths(
    sheet: Worksheet,
    names: Sequence[str],
    columns: Sequence[Column],
    rows: Sequence[Sequence[str]],
    computed: set[int],
) -> None:
    for at, (name, column) in enumerate(zip(names, columns, strict=False)):
        texts = (row[at] for row in rows if at not in computed and at < len(row))
        widest = max([len(name) + 4, *(len(text) + 2 for text in texts)])
        widest_allowed = _MAX_WIDTH if column.type is ColumnType.TEXT else 24
        width = min(widest_allowed, max(_MIN_WIDTH, widest))
        sheet.column_dimensions[get_column_letter(at + 1)].width = width


def _set_up_page(sheet: Worksheet, columns: int, first: int, last: int | None) -> None:
    """The header frozen and, with rows up to `last`, filterable; landscape, one page wide."""
    sheet.freeze_panes = _at(sheet, first, 1)
    if last is not None:
        sheet.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(columns)}{last}"
    sheet.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW}"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


@dataclass(frozen=True, slots=True)
class _Body:
    """The table's data rows, and what their cells share."""

    columns: Sequence[Column]
    formulas: Mapping[int, Formula]
    currency: Currency | None
    """The one most often written in the sheet."""
    whole: Sequence[bool]
    """By column: whether its numbers are all whole."""
    unsupported: tuple[str, ...]
    flagged: re.Pattern[str] | None
    """Finds `unsupported` in a cell."""
    first: int
    last: int

    def formats(self) -> list[str]:
        return [
            _format(column, self.currency, whole=self.whole[at], computed=at in self.formulas)
            for at, column in enumerate(self.columns)
        ]

    def lay_row(
        self, sheet: Worksheet, number: int, row: Sequence[str], width: int, *, band: bool
    ) -> None:
        inputs = _Inputs(self.formulas, row, self.columns)
        for at in range(width):
            cell = _at(sheet, number, at + 1)
            if at in self.formulas:
                self._computed(cell, at, inputs, band=band)
            else:
                self._filled(cell, at, row[at] if at < len(row) else "", band=band)

    def _filled(self, cell: Cell, at: int, text: str, *, band: bool) -> None:
        column = self.columns[at]
        _value(cell, text, column)
        # An amount keeps its own currency where a column mixes them (and goes untotalled).
        figure = figure_of(text)
        own = (figure and figure.currency) or self.currency
        _style_cell(cell, column, _format(column, own, whole=self.whole[at]), band=band)
        if text in self.unsupported or (self.flagged and self.flagged.search(text)):
            _flag(cell, UNSUPPORTED_COMMENT)

    def _computed(self, cell: Cell, at: int, inputs: "_Inputs", *, band: bool) -> None:
        """A computed cell: its formula, blank and flagged where an input it reads in this row,
        itself or through another formula, is empty or isn't a single value, so neither it nor
        the totals row shows an error, or a zero nobody stated. Filling the input in mends it."""
        formula = self.formulas[at]
        written = formula.excel(cell.row, self.first, self.last)
        unread = inputs.unreadable(formula)
        empty = inputs.empty(formula)
        if empty is not None:
            written = _unless_empty(written, inputs.resting_on_empty(formula), cell.row)
        if unread is not None:
            written = f'=IFERROR({written[1:]},"")'
        cell.value = written
        column = self.columns[at]
        currencies = currencies_read(formula, inputs.row, self.columns, self.formulas)
        own = next(iter(currencies)) if len(currencies) == 1 else None
        own = own if currencies else self.currency
        _style_cell(cell, column, _format(column, own, computed=True), band=band)
        if unread is not None:
            source = self.columns[unread]
            _flag(
                cell,
                f"Not calculated: “{source.name}” holds “{inputs.row[unread]}”, which isn't a "
                f"single {single(source)}. Correct it there and this fills in.",
            )
        elif empty is not None:
            _flag(
                cell,
                f"Not calculated: “{self.columns[empty].name}” is empty in this row. Enter it "
                "there and this fills in.",
            )


def _value(cell: Cell, text: str, column: Column) -> None:
    """`text` typed as its column says, or kept as text where it doesn't read as one."""
    if not text:
        return
    value = value_of(text, column)
    if value is None:
        _text(cell, text)
    else:
        cell.value = value


def _unless_empty(written: str, inputs: Sequence[int], row: int) -> str:
    """`written`, blank while any of `inputs` in its row is."""
    empty = [f'{get_column_letter(at + 1)}{row}=""' for at in inputs]
    test = empty[0] if len(empty) == 1 else f"OR({','.join(empty)})"
    return f'=IF({test},"",{written[1:]})'


@dataclass(frozen=True, slots=True)
class _Inputs:
    """What a formula reads in one `row`, itself or through the other `formulas`. Each computed
    column is answered once, or a chain of them would take twice as long for each link."""

    formulas: Mapping[int, Formula]
    row: Sequence[str]
    columns: Sequence[Column]
    _empty: dict[int, int | None] = field(default_factory=dict[int, int | None])
    _unreadable: dict[int, int | None] = field(default_factory=dict[int, int | None])

    def resting_on_empty(self, formula: Formula) -> list[int]:
        """The cells `formula` reads that are empty, or will show empty as they rest on one."""
        return [
            at
            for at in sorted(formula.cells - formula.may_be_blank)
            if (
                self._empty_behind(at) is not None
                if at in self.formulas
                else missing(self._text(at), self.columns[at])
            )
        ]

    def empty(self, formula: Formula) -> int | None:
        """The first empty column `formula` rests on without allowing for it."""
        for at in self.resting_on_empty(formula):
            return self._empty_behind(at) if at in self.formulas else at
        return None

    def unreadable(self, formula: Formula) -> int | None:
        """The first column `formula` rests on whose value calculations can't read."""
        for at in sorted(formula.cells):
            if at in self.formulas:
                found = self._unreadable_behind(at)
                if found is not None:
                    return found
            elif unreadable(self._text(at), self.columns[at]):
                return at
        return None

    def _empty_behind(self, at: int) -> int | None:
        if at not in self._empty:
            self._empty[at] = self.empty(self.formulas[at])
        return self._empty[at]

    def _unreadable_behind(self, at: int) -> int | None:
        if at not in self._unreadable:
            self._unreadable[at] = self.unreadable(self.formulas[at])
        return self._unreadable[at]

    def _text(self, at: int) -> str:
        return self.row[at] if at < len(self.row) else ""


def _flag(cell: Cell, why: str) -> None:
    cell.fill = PatternFill("solid", start_color=_FLAG_FILL)
    cell.font = Font(name=FONT, size=11, color=_WARNING)
    cell.comment = _comment(why, width=220)


def _style_cell(cell: Cell, column: Column, number_format: str, *, band: bool) -> None:
    cell.font = Font(name=FONT, size=11, color=_INK)
    cell.border = Border(bottom=Side(style="thin", color=_RULE))
    cell.alignment = Alignment(
        vertical="top",
        wrap_text=column.type is ColumnType.TEXT,
        horizontal="center" if column.type is ColumnType.BOOLEAN else None,
    )
    if band:
        cell.fill = PatternFill("solid", start_color=_BAND)
    cell.number_format = number_format


def _format(
    column: Column, currency: Currency | None, *, whole: bool = False, computed: bool = False
) -> str:
    """How a column's values show. A number shows decimals only where its column has them;
    a computed one could be anything, so General shows it as it comes."""
    match column.type:
        case ColumnType.NUMBER:
            return "General" if computed else _WHOLE if whole else _DECIMAL
        case ColumnType.CURRENCY:
            prefix = f'"{currency.symbol}"' if currency else ""
            if currency and currency.in_lakhs:
                return _LAKHS.format(prefix)
            return f"{prefix}#,##0.00;-{prefix}#,##0.00;{prefix}0"
        case ColumnType.PERCENTAGE:
            return "0.0%"
        case ColumnType.DATE:
            return _DATE_FORMAT
        case _:
            return "General"


def _totals(
    sheet: Worksheet,
    columns: Sequence[Column],
    totals: Sequence[str],
    formats: Sequence[str],
    *,
    first: int,
    last: int,
) -> None:
    row = last + 1
    for at, column in enumerate(columns):
        cell = _at(sheet, row, at + 1)
        total = totals[at] if at < len(totals) else ""
        letter = get_column_letter(at + 1)
        if total:
            subtotal = f"SUBTOTAL({_SUBTOTAL[Total(total)]},{letter}{first}:{letter}{last})"
            # An average of nothing is an error; the other totals of nothing are 0.
            averaged = Total(total) is Total.AVERAGE
            cell.value = f'=IFERROR({subtotal},"")' if averaged else f"={subtotal}"
            cell.number_format = _total_format(Total(total), column, formats[at])
        elif at == 0:
            _text(cell, TOTAL_LABEL)
        cell.font = Font(name=FONT, size=11, bold=True, color=_INK)
        cell.fill = PatternFill("solid", start_color=_TOTAL_FILL)
        cell.border = Border(
            top=Side(style="medium", color=_ACCENT), bottom=Side(style="thin", color=_RULE)
        )
    sheet.row_dimensions[row].height = 20


def _total_format(total: Total, column: Column, column_format: str) -> str:
    if total is Total.COUNT:
        return _WHOLE
    if total is Total.AVERAGE and column.type is ColumnType.NUMBER:
        return _DECIMAL
    return column_format


def _dropdowns(
    workbook: Workbook,
    sheet: Worksheet,
    columns: Sequence[Column],
    computed: set[int],
    *,
    first: int,
    last: int,
) -> None:
    """Enum and Yes/No columns choose from their options, kept on a hidden sheet so an option
    may hold a comma. Not a computed one: choosing would overwrite its formula."""
    chosen = [(at, c) for at, c in enumerate(columns) if c.choices and at not in computed]
    if not chosen:
        return
    lists = workbook.create_sheet("Lists")
    lists.sheet_state = "hidden"
    for at, column in chosen:
        letter = get_column_letter(at + 1)
        for offset, option in enumerate(column.choices, start=1):
            _text(_at(lists, offset, at + 1), option)
        source = f"{quote_sheetname(lists.title)}!${letter}$1:${letter}${len(column.choices)}"
        validation = DataValidation(
            type="list",
            formula1=source,
            allow_blank=True,
            showErrorMessage=True,
            errorTitle="Not an option",
            error=f"Pick one of the options for {column.name}.",
            sqref=f"{letter}{first}:{letter}{last}",
        )
        sheet.add_data_validation(validation)


def _about(
    sheet: Worksheet,
    artifact: Artifact,
    draft: Draft,
    table: Block | None,
    notes: Block | None,
) -> None:
    for letter, width in (("A", 26), ("B", 14), ("C", 60), ("D", 44)):
        sheet.column_dimensions[letter].width = width
    row = 4 if Source.INTERNAL in artifact.request.sources else 3
    if table is not None and table.text:
        row = _heading(sheet, row + 1, "Each row")
        _write(sheet, row, 1, table.text)
        row += 1
    row = _columns_section(sheet, row, artifact.request.columns, table)
    if notes is not None and notes.items:
        row = _list_section(sheet, row, "Notes", notes.items)
    in_table = len(table.unsupported) if table else 0
    row = _flag_line(sheet, row, in_table + len(draft.unsupported_in_heading))
    if lines := source_lines(artifact, draft):
        row = _list_section(sheet, row, SOURCES_HEADING, lines, color=_MUTED)
    _write(sheet, row + 1, 1, AI_NOTE, size=9, italic=True, color=_MUTED)


def _columns_section(
    sheet: Worksheet, row: int, columns: Sequence[Column], table: Block | None
) -> int:
    """What each column holds and how it is filled, after `row`; the row after it."""
    row = _heading(sheet, row + 1, "Columns")
    for at, label in enumerate(("Column", "Type", "What it holds", "How it is filled"), start=1):
        cell = _write(sheet, row, at, label, bold=True, color=_WHITE)
        cell.fill = PatternFill("solid", start_color=_ACCENT)
    row += 1
    formulas = table.formulas if table else ()
    for at, column in enumerate(columns):
        written = formulas[at] if at < len(formulas) else ""
        filled = f"Formula: {written}" if written else "From the call and Materials"
        if column.type is ColumnType.ENUM:
            filled += f". One of: {', '.join(column.options)}"
        for place, value in enumerate(
            (column.name, _TYPE_LABELS[column.type], column.description, filled), start=1
        ):
            cell = _write(sheet, row, place, value, bold=place == 1)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=Side(style="thin", color=_RULE))
        row += 1
    return row


def _list_section(
    sheet: Worksheet,
    row: int,
    heading: str,
    items: Sequence[str],
    *,
    color: str = _INK,
) -> int:
    """`items` bulleted under `heading`, after `row`; the row after them."""
    row = _heading(sheet, row + 1, heading)
    for item in items:
        _write(sheet, row, 1, f"•  {item}", color=color)
        row += 1
    return row


def _flag_line(sheet: Worksheet, row: int, flagged: int) -> int:
    """How many values no source states, if any, after `row`; the row after that."""
    if not flagged:
        return row
    count = f"{flagged} value{'s' if flagged != 1 else ''}"
    line = f"⚠ {count} not found in the call or Materials, highlighted in amber on the sheet."
    _write(sheet, row + 1, 1, line, bold=True, color=_WARNING)
    return row + 2


def _heading(sheet: Worksheet, row: int, text: str) -> int:
    """A section's heading at `row`; the row after it."""
    _write(sheet, row, 1, text, size=12, bold=True, color=_ACCENT)
    return row + 1


def _write(
    sheet: Worksheet,
    row: int,
    column: int,
    text: str,
    *,
    size: int = 10,
    bold: bool = False,
    italic: bool = False,
    color: str = _INK,
) -> Cell:
    cell = _text(_at(sheet, row, column), text)
    cell.font = Font(name=FONT, size=size, bold=bold, italic=italic, color=color)
    return cell


def _at(sheet: Worksheet, row: int, column: int) -> Cell:
    """The cell at `row`, `column` (from 1): never a merged one, as nothing here is merged."""
    cell = sheet.cell(row, column)
    assert isinstance(cell, Cell)
    return cell


def _text(cell: Cell, text: str) -> Cell:
    """`text` as text, even one starting "=" that a spreadsheet would otherwise run."""
    cell.value = _clean(text)
    cell.data_type = "s"
    return cell


def _clean(text: str) -> str:
    """`text` without the control characters an XLSX file can't hold, within a cell's limit."""
    return ILLEGAL_CHARACTERS_RE.sub("", text)[:_CELL_CHARS]


def _comment(text: str, *, width: int) -> Comment:
    comment = Comment(_clean(text), COMMENT_AUTHOR)
    comment.width = width
    comment.height = 90
    return comment


def _currency(rows: Sequence[Sequence[str]], columns: Sequence[Column]) -> Currency | None:
    """The currency the sheet's amounts are in: the one most often written."""
    found = Counter(
        figure.currency
        for row in rows
        for value, column in zip(row, columns, strict=False)
        if column.type is ColumnType.CURRENCY and (figure := figure_of(value)) and figure.currency
    )
    return found.most_common(1)[0][0] if found else None


def _all_whole(rows: Sequence[Sequence[str]], at: int, column: Column) -> bool:
    """Whether every value in a Number column is a whole number."""
    values = [value_of(row[at], column) for row in rows if at < len(row)]
    return all(not isinstance(value, float) for value in values)
