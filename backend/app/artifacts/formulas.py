"""Spreadsheet formulas the model writes by column name, checked and turned into Excel's.

A computed column has one formula for every row. `[Price]` is the Price cell of the same row;
`{Price}` is the whole Price column, for aggregates such as `=[Price]/SUM({Price})` or
`=RANK([Score],{Score})`. Nothing else may be referred to: no cell addresses, other sheets,
defined names or files. Only the classic functions every spreadsheet app computes are allowed,
so the file never carries a function that links out, runs code or recalculates on its own.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from openpyxl.utils import get_column_letter

MAX_FORMULA_CHARS = 400

FUNCTIONS = frozenset(
    {
        "ABS", "AND", "AVERAGE", "AVERAGEIF", "AVERAGEIFS", "CEILING", "CONCATENATE", "COUNT",
        "COUNTA", "COUNTBLANK", "COUNTIF", "COUNTIFS", "DATE", "DATEDIF", "DAY", "EDATE",
        "EOMONTH", "EXP", "FLOOR", "FV", "IF", "IFERROR", "INT", "IRR", "ISBLANK", "ISNUMBER",
        "LEFT", "LEN", "LN", "LOG10", "LOWER", "MAX", "MEDIAN", "MID", "MIN", "MOD", "MONTH",
        "NETWORKDAYS", "NOT", "NPER", "NPV", "OR", "PMT", "POWER", "PRODUCT", "PROPER", "PV",
        "RANK", "RATE", "RIGHT", "ROUND", "ROUNDDOWN", "ROUNDUP", "SQRT", "STDEV", "SUBSTITUTE",
        "SUM", "SUMIF", "SUMIFS", "SUMPRODUCT", "TEXT", "TRIM", "UPPER", "VALUE", "WEEKDAY",
        "WORKDAY", "YEAR", "YEARFRAC",
    }
)  # fmt: skip
"""Functions Excel, Google Sheets, Numbers and LibreOffice all compute, none of them volatile
(TODAY, RAND) or able to reach outside the sheet (INDIRECT, HYPERLINK, WEBSERVICE)."""

_TOKEN = re.compile(
    r"""
    (?P<cell>\[[^\[\]{}]+\])
    |(?P<column>\{[^\[\]{}]+\})
    |(?P<string>"(?:[^"]|"")*")
    |(?P<number>\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)
    |(?P<function>[A-Za-z][A-Za-z0-9]*(?=\s*\())
    |(?P<boolean>(?i:TRUE|FALSE)\b)
    |(?P<operator><>|<=|>=|[-+*/^&=<>(),%])
    |(?P<space>\s+)
    """,
    re.VERBOSE,
)


_LEAST_ARGUMENTS = {
    **dict.fromkeys(
        (
            "AVERAGEIF", "CEILING", "COUNTIF", "COUNTIFS", "EDATE", "EOMONTH", "FLOOR",
            "IF", "IFERROR", "MOD", "NETWORKDAYS", "NPV", "POWER", "RANK", "ROUND", "ROUNDDOWN",
            "ROUNDUP", "SUMIF", "TEXT", "WORKDAY", "YEARFRAC",
        ),
        2,
    ),
    **dict.fromkeys(
        (
            "AVERAGEIFS", "DATE", "DATEDIF", "FV", "MID", "NPER", "PMT", "PV", "RATE",
            "SUBSTITUTE", "SUMIFS",
        ),
        3,
    ),
}  # fmt: skip
"""Functions Excel won't open with fewer arguments than these; every other takes one."""
_INFIX = frozenset({"+", "-", "*", "/", "^", "&", "=", "<>", "<", ">", "<=", ">="})


class FormulaError(ValueError):
    """A formula that isn't allowed or doesn't make sense: the message says why."""


@dataclass(frozen=True, slots=True)
class Formula:
    """A checked formula, still by column name."""

    written: str
    """As the model wrote it, starting "="."""
    cells: frozenset[int]
    """The columns it reads in the same row, by index."""
    columns: frozenset[int]
    """The columns it reads whole, by index."""
    may_be_blank: frozenset[int]
    """Those of `cells` it allows for being empty: it adds or counts them, or asks whether
    they are."""
    _parts: tuple[tuple[str, str | int], ...]

    @property
    def reads(self) -> frozenset[int]:
        return self.cells | self.columns

    def excel(self, row: int, first_row: int, last_row: int) -> str:
        """The formula for sheet row `row`, the data running from `first_row` to `last_row`;
        the first column is A."""
        out: list[str] = []
        for kind, value in self._parts:
            if kind == "cell":
                out.append(f"{_letter(value)}{row}")
            elif kind == "column":
                letter = _letter(value)
                out.append(f"${letter}${first_row}:${letter}${last_row}")
            else:
                out.append(str(value))
        return "=" + "".join(out)


def parse(written: str, names: Sequence[str], *, own: int) -> Formula:
    """`written` checked as column `own`'s formula among columns `names`. Raises FormulaError."""
    text = written.strip()
    if not text.startswith("="):
        raise FormulaError("A formula must start with =.")
    if len(text) > MAX_FORMULA_CHARS:
        raise FormulaError("The formula is too long.")
    index = {name.strip().casefold(): at for at, name in enumerate(names)}
    tokens: list[tuple[str, str]] = []
    parts: list[tuple[str, str | int]] = []
    cells: set[int] = set()
    columns: set[int] = set()
    position = 1
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise FormulaError(f"The formula has something not allowed: {text[position:][:20]!r}.")
        position = match.end()
        kind = match.lastgroup or ""
        token = match.group()
        if kind == "space":
            continue
        tokens.append((kind, token))
        if kind in {"cell", "column"}:
            at = index.get(token[1:-1].strip().casefold())
            if at is None:
                raise FormulaError(f"The formula refers to a column that doesn't exist: {token}.")
            if at == own:
                raise FormulaError("A formula can't refer to its own column.")
            (cells if kind == "cell" else columns).add(at)
            parts.append((kind, at))
            continue
        if kind == "function":
            name = token.upper()
            if name not in FUNCTIONS:
                raise FormulaError(f"The formula uses a function that isn't allowed: {name}.")
            token = name
        elif kind == "boolean":
            token = token.upper()
        parts.append(("text", token))
    if not parts:
        raise FormulaError("The formula is empty.")
    _Grammar(tokens).check()
    may_be_blank = frozenset(index[name] for name in _may_be_blank(tokens))
    return Formula(text, frozenset(cells), frozenset(columns), may_be_blank, tuple(parts))


_PASSES_OVER_BLANKS = frozenset(
    {
        "AVERAGE", "COUNT", "COUNTA", "COUNTBLANK", "ISBLANK", "ISNUMBER", "MAX", "MEDIAN", "MIN",
        "SUM",
    }
)  # fmt: skip
"""Functions that leave out, or ask about, an empty cell given to them directly."""
_COMPARISONS = frozenset({"=", "<>", "<", ">", "<=", ">="})
_NOTHING = frozenset({'""', "0"})


def _may_be_blank(tokens: Sequence[tuple[str, str]]) -> set[str]:
    """The names of the row's cells the formula allows for being empty: given directly to a
    function that passes over blanks, or compared with "" or 0."""
    found: set[str] = set()
    functions: list[str] = []
    padded = [("", ""), ("", ""), *tokens, ("", ""), ("", "")]
    for at in range(2, len(padded) - 2):
        kind, token = padded[at]
        before, after = padded[at - 1][1], padded[at + 1][1]
        if token == "(":
            functions.append(before.upper() if padded[at - 1][0] == "function" else "")
        elif token == ")":
            functions.pop()
        elif kind == "cell":
            direct = before in {"(", ","} and after in {")", ","}
            passed_over = direct and functions[-1] in _PASSES_OVER_BLANKS
            compared = (after in _COMPARISONS and padded[at + 2][1] in _NOTHING) or (
                before in _COMPARISONS and padded[at - 2][1] in _NOTHING
            )
            if passed_over or compared:
                found.add(token[1:-1].strip().casefold())
    return found


class _Grammar:
    """Whether a formula's tokens make one expression, as Excel must read it: a file with a
    formula it can't read is one Excel calls damaged."""

    def __init__(self, tokens: Sequence[tuple[str, str]]) -> None:
        self._tokens = tokens
        self._at = 0

    def check(self) -> None:
        self._expression()
        if self._at < len(self._tokens):
            if self._next == ")":
                raise FormulaError("The formula's brackets don't match.")
            raise FormulaError(f"The formula needs an operator or a comma before {self._next}.")

    @property
    def _next(self) -> str:
        """The token to read next, "" at the end."""
        return self._tokens[self._at][1] if self._at < len(self._tokens) else ""

    def _expression(self) -> None:
        self._operand()
        while self._next in _INFIX:
            self._at += 1
            self._operand()

    def _operand(self) -> None:
        while self._next in {"+", "-"}:
            self._at += 1
        kind, token = self._tokens[self._at] if self._next else ("", "the end")
        self._at += 1
        if token == "(":
            self._expression()
            self._close()
        elif kind == "function":
            self._arguments(token.upper())
        elif kind in {"", "operator"}:
            raise FormulaError(f"The formula has nothing to work on before {token}.")
        while self._next == "%":
            self._at += 1

    def _arguments(self, function: str) -> None:
        self._at += 1  # its opening bracket, which made the token a function
        given = 1
        self._expression()
        while self._next == ",":
            self._at += 1
            given += 1
            if self._next not in {",", ")"}:  # Excel takes one left out: IF([Seats]>5,,1)
                self._expression()
        self._close()
        if given < (least := _LEAST_ARGUMENTS.get(function, 1)):
            raise FormulaError(f"{function} needs at least {least} arguments.")

    def _close(self) -> None:
        if not self._next:
            raise FormulaError("The formula's brackets don't match.")
        if self._next != ")":
            raise FormulaError(f"The formula needs an operator or a comma before {self._next}.")
        self._at += 1


def check_order(formulas: Mapping[int, Formula]) -> None:
    """Raises FormulaError if computed columns depend on one another in a circle."""
    try:
        TopologicalSorter({at: formula.reads for at, formula in formulas.items()}).prepare()
    except CycleError as error:
        raise FormulaError("Two or more formulas depend on each other in a circle.") from error


def _letter(index: str | int) -> str:
    return get_column_letter(int(index) + 1)
