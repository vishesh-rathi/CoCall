"""Spreadsheet formulas: written by column name, checked, and turned into Excel's (ticket 46)."""

import pytest
from openpyxl.utils import FORMULAE

from app.artifacts.formulas import FUNCTIONS, FormulaError, check_order, parse

NAMES = ["Item", "Quantity", "Unit price", "Amount", "Share"]


def test_a_same_row_reference_becomes_that_rows_cell() -> None:
    formula = parse("=[Quantity]*[Unit price]", NAMES, own=3)

    assert formula.excel(7, 5, 12) == "=B7*C7"
    assert formula.cells == {1, 2}


def test_a_whole_column_reference_becomes_the_data_range() -> None:
    formula = parse("=[Amount]/SUM({Amount})", NAMES, own=4)

    assert formula.excel(6, 5, 12) == "=D6/SUM($D$5:$D$12)"
    assert formula.reads == {3}


def test_names_match_whatever_their_case_and_functions_are_written_upper_case() -> None:
    formula = parse('=if([ quantity ]>10, "Bulk", "Retail")', NAMES, own=0)

    assert formula.excel(5, 5, 5) == '=IF(B5>10,"Bulk","Retail")'


@pytest.mark.parametrize(
    "written",
    [
        "=[Quantity]*",
        "=()+[Quantity]",
        '=[Quantity]"x"',
        "=[Quantity] [Unit price]",
        '=IF([Quantity]>0 "y")',
        "=IF([Quantity]>0)",
        "=ROUND([Quantity])",
        "=SUM()",
        "=[Quantity])",
        "=[Quantity],2",
        "=*2",
    ],
)
def test_what_excel_couldnt_read_is_refused(written: str) -> None:
    with pytest.raises(FormulaError):
        parse(written, NAMES, own=3)


@pytest.mark.parametrize(
    "written",
    [
        "=-[Quantity]*-2",
        "=[Quantity]*18%",
        "=([Quantity]+1)*([Unit price]-2)^2",
        '=IFERROR(ROUND([Unit price]/[Quantity],2),"")',
        '=IF(AND([Quantity]>=5,[Quantity]<>7),"yes",IF(TRUE,,"no"))',
        '=[Item]&" x "&[Quantity]',
        "=COUNTIF({Item},[Item])",
    ],
)
def test_what_excel_reads_is_kept(written: str) -> None:
    assert parse(written, NAMES, own=3).written == written


@pytest.mark.parametrize(
    ("written", "why"),
    [
        ("[Quantity]*2", "start with ="),
        ("=B2*C2", "not allowed"),
        ("=Sheet2!A1", "not allowed"),
        ("=[Discount]*2", "doesn't exist"),
        ("=[Amount]*2", "its own column"),
        ('=INDIRECT("A1")', "isn't allowed: INDIRECT"),
        ('=HYPERLINK("http://x")', "isn't allowed: HYPERLINK"),
        ('=WEBSERVICE("http://x")', "isn't allowed"),
        ("=cmd|' /C calc'!A0", "not allowed"),
        ("=SUM([Quantity]", "brackets"),
        ("=", "empty"),
    ],
)
def test_anything_but_columns_and_allowed_functions_is_refused(written: str, why: str) -> None:
    with pytest.raises(FormulaError, match=why):
        parse(written, NAMES, own=3)


def test_formulas_depending_on_each_other_in_a_circle_are_refused() -> None:
    amount = parse("=[Share]*2", NAMES, own=3)
    share = parse("=[Amount]/SUM({Amount})", NAMES, own=4)

    with pytest.raises(FormulaError, match="circle"):
        check_order({3: amount, 4: share})


def test_formulas_building_on_one_another_are_fine() -> None:
    amount = parse("=[Quantity]*[Unit price]", NAMES, own=3)
    share = parse("=[Amount]/SUM({Amount})", NAMES, own=4)

    check_order({3: amount, 4: share})


def test_every_allowed_function_is_one_excel_knows_without_a_prefix() -> None:
    assert FUNCTIONS <= FORMULAE


@pytest.mark.parametrize(
    "written",
    [
        "=[Quantity]*१०",
        "=ROUND([Quantity],2,3)",
        "=ABS([Quantity],1)",
        "=IF([Quantity]>1,2,3,4)",
        '=LEFT("a",1,2)',
    ],
)
def test_a_formula_excel_would_refuse_to_open_is_refused(written: str) -> None:
    with pytest.raises(FormulaError):
        parse(written, NAMES, own=3)
