"""A Spreadsheet laid out as XLSX: typed, formatted values, live formulas, dropdowns, a totals
row, flagged values highlighted, and an About sheet with the sources and AI note (ticket 46)."""

from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    Block,
    BlockKind,
    Column,
    ColumnType,
    Draft,
    Length,
    Source,
    Version,
    VersionStatus,
)
from app.artifacts.xlsx import HEADER_ROW, UNSUPPORTED_COMMENT, sheet_name, to_xlsx
from app.materials import Passage

AT = datetime(2026, 12, 14, 6, 30, tzinfo=UTC)
RUPEES = '[>=10000000]"₹"##\\,##\\,##\\,##0.00;[>=100000]"₹"##\\,##\\,##0.00;"₹"#,##0.00'
COLUMNS = (
    Column("Plan", ColumnType.TEXT, "The plan's name"),
    Column("Seats", ColumnType.NUMBER, "Seats quoted"),
    Column("Price", ColumnType.CURRENCY, "Monthly price per seat"),
    Column("Total", ColumnType.CURRENCY, "Seats times price"),
    Column("Discount", ColumnType.PERCENTAGE, "Discount offered"),
    Column("Starts", ColumnType.DATE, "When it starts"),
    Column("Tier", ColumnType.ENUM, "Deal size", ("Small, local", "Large")),
    Column("Agreed", ColumnType.BOOLEAN, "Whether the client agreed"),
)


def artifact(*ticked: Source) -> Artifact:
    return Artifact(
        id=uuid4(),
        meeting_id=uuid4(),
        requested_by="Asha",
        request=ArtifactRequest(
            ArtifactKind.SPREADSHEET,
            "Compare the plans",
            Length.SHORT,
            frozenset(ticked or {Source.TRANSCRIPT, Source.SHAREABLE}),
            COLUMNS,
        ),
        created_at=AT,
        versions=(Version(1, VersionStatus.WRITING, AT),),
    )


def draft(
    rows: list[tuple[str, ...]],
    *,
    unsupported: tuple[str, ...] = (),
    title: str = "Plan Comparison: Acme",
    formulas: dict[int, str] | None = None,
) -> Draft:
    written = {3: "=[Seats]*[Price]", **(formulas or {})}
    table = Block(
        kind=BlockKind.SHEET,
        text="One plan quoted",
        rows=(tuple(c.name for c in COLUMNS), *rows),
        formulas=tuple(written.get(at, "") for at in range(len(COLUMNS))),
        totals=("", "sum", "", "sum", "", "", "", ""),
        sources=("transcript", "P1"),
        unsupported=unsupported,
    )
    notes = Block(kind=BlockKind.BULLETS, items=("The start date is to be confirmed.",))
    passage = Passage(uuid4(), "pricing.pdf", "page 2", "Enterprise: 40 lakh")
    return Draft(
        title,
        (table, notes),
        (passage,),
        said_from=AT,
        subtitle="Quoted on the call",
    )


ROWS = [
    ("Enterprise", "20", "₹40 lakh", "", "12.5%", "5 January 2027", "Large", "Yes"),
    ('=HYPERLINK("http://evil")', "4", "₹2,500", "", "", "", "Small, local", "No"),
]


def workbook(
    rows: list[tuple[str, ...]] = ROWS,
    *,
    unsupported: tuple[str, ...] = (),
    title: str = "Plan Comparison: Acme",
) -> tuple[Worksheet, Worksheet]:
    content = to_xlsx(artifact(), draft(rows, unsupported=unsupported, title=title), "Acme call")
    book = load_workbook(BytesIO(content))
    table, about = book.worksheets[0], book["About"]
    return table, about


def note_on(sheet: Worksheet, row: int, column: int) -> str:
    comment = sheet.cell(row, column).comment
    assert comment is not None
    return comment.text


def test_the_title_block_and_header_head_the_table() -> None:
    table, _ = workbook()

    assert table.title == "Plan Comparison Acme"
    assert table["A1"].value == "Plan Comparison: Acme"
    assert "Quoted on the call · Acme call · Prepared by CoCall for Asha" in table["A2"].value
    assert [c.value for c in table[HEADER_ROW]] == [c.name for c in COLUMNS]
    assert note_on(table, HEADER_ROW, 2).startswith("Seats quoted")
    assert table.freeze_panes == f"A{HEADER_ROW + 1}"
    assert table.auto_filter.ref == f"A{HEADER_ROW}:H{HEADER_ROW + 2}"


def test_values_are_typed_and_formatted_by_column() -> None:
    table, _ = workbook()
    first = HEADER_ROW + 1

    assert table.cell(first, 2).value == 20
    assert table.cell(first, 3).value == 4_000_000
    assert table.cell(first, 2).number_format == "#,##0"
    assert table.cell(first, 3).number_format == RUPEES
    assert table.cell(first, 5).value == 0.125
    assert table.cell(first, 5).number_format == "0.0%"
    assert table.cell(first, 6).value == datetime(2027, 1, 5)
    assert table.cell(first, 6).number_format == "d mmm yyyy"
    assert table.cell(first, 7).value == "Large"


def test_computed_columns_are_live_formulas_with_a_filtered_total() -> None:
    table, _ = workbook()
    first, last = HEADER_ROW + 1, HEADER_ROW + 2

    assert table.cell(first, 4).value == f"=B{first}*C{first}"
    assert table.cell(last, 4).value == f"=B{last}*C{last}"
    assert table.cell(last + 1, 1).value == "Total"
    assert table.cell(last + 1, 2).value == f"=SUBTOTAL(109,B{first}:B{last})"
    assert table.cell(last + 1, 4).value == f"=SUBTOTAL(109,D{first}:D{last})"
    assert table.cell(last + 1, 3).value is None


def test_text_that_looks_like_a_formula_stays_text() -> None:
    table, _ = workbook()

    cell = table.cell(HEADER_ROW + 2, 1)
    assert cell.value == '=HYPERLINK("http://evil")'
    assert cell.data_type == "s"


def test_enum_and_yes_no_columns_choose_from_their_options() -> None:
    content = to_xlsx(artifact(), draft(ROWS), "Acme call")
    book = load_workbook(BytesIO(content))
    table, lists = book.worksheets[0], book["Lists"]

    validations = {str(v.sqref): v.formula1 for v in table.data_validations.dataValidation}
    assert validations[f"G{HEADER_ROW + 1}:G{HEADER_ROW + 2}"] == "'Lists'!$G$1:$G$2"
    assert validations[f"H{HEADER_ROW + 1}:H{HEADER_ROW + 2}"] == "'Lists'!$H$1:$H$2"
    assert book.sheetnames == [table.title, "About", "Lists"]
    assert lists.sheet_state == "hidden"  # pyright: ignore[reportUnknownMemberType]
    assert [str(c.value) for c in lists["G"]] == ["Small, local", "Large"]


def test_unsupported_figures_are_highlighted_with_a_note() -> None:
    table, about = workbook(unsupported=("₹2,500",))

    flagged = table.cell(HEADER_ROW + 2, 3)
    fill = str(flagged.fill.fgColor.rgb)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    assert fill.endswith("FDF1D8")
    assert note_on(table, HEADER_ROW + 2, 3).startswith(UNSUPPORTED_COMMENT)
    assert table.cell(HEADER_ROW + 1, 3).comment is None
    texts = [c.value for row in about.iter_rows() for c in row if c.value]
    assert any("1 value not found in the call or Materials" in str(t) for t in texts)


def test_the_about_sheet_explains_rows_columns_notes_and_sources() -> None:
    _, about = workbook()

    texts = [str(c.value) for row in about.iter_rows() for c in row if c.value]
    assert "One plan quoted" in texts
    assert "Formula: =[Seats]*[Price]" in texts
    assert "From the call and Materials. One of: Small, local, Large" in texts
    assert "•  The start date is to be confirmed." in texts
    assert "•  pricing.pdf, page 2" in texts
    assert any("It can be wrong" in t for t in texts)


def test_internal_materials_are_warned_of_on_both_sheets() -> None:
    content = to_xlsx(artifact(Source.INTERNAL), draft(ROWS), "Acme call")
    book = load_workbook(BytesIO(content))

    assert "Internal Materials" in book.worksheets[0]["A3"].value
    assert any(
        "Internal Materials" in str(c.value) for row in book["About"].iter_rows() for c in row
    )


def test_an_empty_sheet_says_so_without_a_totals_row() -> None:
    table, _ = workbook([])

    assert "No rows" in str(table.cell(HEADER_ROW + 1, 1).value)
    assert table.cell(HEADER_ROW + 2, 1).value is None


def test_sheet_names_are_ones_excel_accepts() -> None:
    assert sheet_name("Q1/Q2 [draft]: costs?") == "Q1 Q2 draft costs"
    assert len(sheet_name("x" * 80)) == 31
    assert sheet_name("***") == "Sheet"


def test_sheet_names_never_clash_with_ours_or_excels_reserved_one() -> None:
    assert sheet_name("About") == "About table"
    assert sheet_name("lists") == "lists table"
    assert sheet_name("History") == "History table"


def test_a_title_named_like_our_lists_sheet_keeps_the_dropdowns_working() -> None:
    content = to_xlsx(artifact(), draft(ROWS, title="Lists"), "Acme call")
    book = load_workbook(BytesIO(content))

    assert book.sheetnames == ["Lists table", "About", "Lists"]
    validations = [v.formula1 for v in book["Lists table"].data_validations.dataValidation]
    assert "'Lists'!$G$1:$G$2" in validations


def test_control_characters_never_break_the_file() -> None:
    rows = [("Enter\x07prise\x00", "20", "₹40 lakh", "", "", "", "Large", "Yes")]

    table, _ = workbook(rows, title="Plan\x01 Comparison")

    assert table.cell(HEADER_ROW + 1, 1).value == "Enterprise"
    assert table["A1"].value == "Plan Comparison"


def test_a_flag_marks_only_the_figure_it_names() -> None:
    table, _ = workbook(unsupported=("4",))

    assert table.cell(HEADER_ROW + 2, 2).comment is not None
    assert table.cell(HEADER_ROW + 1, 2).comment is None
    assert table.cell(HEADER_ROW + 1, 3).comment is None


def test_an_amount_in_another_currency_keeps_its_own_symbol() -> None:
    rows = [ROWS[0], ("Starter", "4", "$900", "", "", "", "Small, local", "No")]

    table, _ = workbook(rows)

    assert table.cell(HEADER_ROW + 1, 3).number_format == RUPEES
    assert table.cell(HEADER_ROW + 2, 3).number_format.startswith('"$"')


def test_a_computed_choice_column_gets_no_dropdown() -> None:
    content = to_xlsx(artifact(), draft(ROWS, formulas={7: '=IF([Seats]>10,"Yes","No")'}), "x")
    table = load_workbook(BytesIO(content)).worksheets[0]

    ranges = [str(v.sqref) for v in table.data_validations.dataValidation]
    assert ranges == [f"G{HEADER_ROW + 1}:G{HEADER_ROW + 2}"]
    assert table.cell(HEADER_ROW + 1, 8).value == f'=IF(B{HEADER_ROW + 1}>10,"Yes","No")'


def test_a_computed_cell_whose_input_isnt_a_single_amount_is_left_blank_saying_why() -> None:
    rows = [ROWS[0], ("Pro", "25", "₹40 to 45 lakh", "", "", "", "Large", "No")]

    table, _ = workbook(rows)

    second = HEADER_ROW + 2
    cell = table.cell(second, 4)
    assert cell.value == f'=IFERROR(B{second}*C{second},"")'
    assert str(cell.fill.fgColor.rgb).endswith("FDF1D8")  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    assert "“Price” holds “₹40 to 45 lakh”" in note_on(table, second, 4)
    assert table.cell(HEADER_ROW + 1, 4).value == f"=B{HEADER_ROW + 1}*C{HEADER_ROW + 1}"


def test_a_formula_built_on_a_blank_one_is_blank_too() -> None:
    rows = [("Pro", "25", "₹40 to 45 lakh", "", "", "", "Large", "No")]
    first = HEADER_ROW + 1
    content = to_xlsx(artifact(), draft(rows, formulas={4: "=[Total]*2"}), "Acme call")

    table = load_workbook(BytesIO(content)).worksheets[0]

    assert table.cell(first, 5).value == f'=IFERROR(D{first}*2,"")'
    assert "“Price” holds “₹40 to 45 lakh”" in note_on(table, first, 5)


def computed(rows: list[tuple[str, ...]], formulas: dict[int, str]) -> Worksheet:
    content = to_xlsx(artifact(), draft(rows, formulas=formulas), "Acme call")
    return load_workbook(BytesIO(content)).worksheets[0]


def test_a_computed_cell_with_an_empty_input_is_blank_not_zero_and_says_what_to_enter() -> None:
    table = computed([("Pro", "25", "", "", "", "", "Large", "No")], {})
    first = HEADER_ROW + 1

    assert table.cell(first, 4).value == f'=IF(C{first}="","",B{first}*C{first})'
    assert "“Price” is empty in this row" in note_on(table, first, 4)


def test_a_formula_resting_on_one_with_an_empty_input_is_blank_too() -> None:
    table = computed([("Pro", "", "", "", "", "", "Large", "No")], {4: "=[Total]*2"})
    first = HEADER_ROW + 1

    assert table.cell(first, 4).value == (f'=IF(OR(B{first}="",C{first}=""),"",B{first}*C{first})')
    assert table.cell(first, 5).value == f'=IF(D{first}="","",D{first}*2)'
    assert "“Seats” is empty in this row" in note_on(table, first, 5)


def test_a_formula_that_allows_for_an_empty_input_still_works_itself_out() -> None:
    first = HEADER_ROW + 1
    row = ("Pro", "", "₹2,500", "", "", "", "Large", "No")
    for written, excel in {
        "=SUM([Seats],[Price])": f"=SUM(B{first},C{first})",
        '=IF([Seats]="",[Price],[Price]*2)': f'=IF(B{first}="",C{first},C{first}*2)',
        "=IF(ISBLANK([Seats]),1,2)": f"=IF(ISBLANK(B{first}),1,2)",
    }.items():
        cell = computed([row], {3: written}).cell(first, 4)
        assert cell.value == excel
        assert cell.comment is None


def test_a_file_that_couldnt_be_read_in_time_is_named_in_the_about_sheet() -> None:
    late = replace(draft(ROWS), left_out=("terms.pdf", "costs.xlsx"))
    about = load_workbook(BytesIO(to_xlsx(artifact(), late, "Acme call")))["About"]

    text = " ".join(str(c.value) for row in about.iter_rows() for c in row if c.value)
    assert "Not used: “terms.pdf” and “costs.xlsx”. CoCall was still reading them" in text


def test_a_date_is_only_a_cell_that_holds_nothing_else() -> None:
    rows = [
        ("Pro", "", "", "", "", "Not before 5 January 2027", "", ""),
        ("Max", "", "", "", "", "5 January 2027.", "", ""),
    ]

    table, _ = workbook(rows)

    assert table.cell(HEADER_ROW + 1, 6).value == "Not before 5 January 2027"
    assert table.cell(HEADER_ROW + 2, 6).value == datetime(2027, 1, 5)


def test_a_computed_amount_takes_the_currency_of_the_amounts_it_reads() -> None:
    rows = [ROWS[0], ("Starter", "4", "$900", "", "", "", "Small, local", "No")]

    table, _ = workbook(rows)

    assert table.cell(HEADER_ROW + 1, 4).number_format == RUPEES
    assert table.cell(HEADER_ROW + 2, 4).number_format.startswith('"$"#,##0.00')


def test_numbers_show_decimals_only_where_a_column_has_them() -> None:
    whole, _ = workbook()
    rows = [ROWS[0], ("Starter", "2.5", "₹2,500", "", "", "", "Small, local", "No")]
    fractional, _ = workbook(rows)

    assert whole.cell(HEADER_ROW + 1, 2).number_format == "#,##0"
    assert whole.cell(HEADER_ROW + 3, 2).number_format == "#,##0"
    assert fractional.cell(HEADER_ROW + 1, 2).number_format == "#,##0.00"


def test_a_long_chain_of_computed_columns_is_laid_out_at_once() -> None:
    names = [f"C{at}" for at in range(40)]
    columns = tuple(Column(name, ColumnType.NUMBER, "n") for name in names)
    table = Block(
        kind=BlockKind.SHEET,
        rows=(tuple(names), ("",) * len(names)),
        formulas=("", *(f"=[C{at}]*2" for at in range(len(names) - 1))),
        totals=("",) * len(names),
    )
    asked = artifact()
    asked = replace(asked, request=replace(asked.request, columns=columns))

    content = to_xlsx(asked, Draft("Chain", (table,), ()), "Acme call")

    assert load_workbook(BytesIO(content)).worksheets[0].cell(HEADER_ROW + 1, 40).value


def test_a_figure_in_the_title_is_flagged_and_counted() -> None:
    titled = replace(draft(ROWS, title="The ₹90 lakh Plan"), unsupported_in_heading=("₹90 lakh",))
    book = load_workbook(BytesIO(to_xlsx(artifact(), titled, "Acme call")))

    assert note_on(book.worksheets[0], 1, 1).startswith(UNSUPPORTED_COMMENT)
    said = [str(c.value) for row in book["About"].iter_rows() for c in row if c.value]
    assert any("1 value not found" in text for text in said)
