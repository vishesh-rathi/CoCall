"""Building a Spreadsheet: in exactly the requester's columns, computed columns as checked
formulas, values tidied to each column's type and checked against the sources (ticket 46)."""

from copy import deepcopy
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from openai.lib._pydantic import to_strict_json_schema
from pydantic import ValidationError

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    ArtifactWriteRefusedError,
    BlockKind,
    Column,
    ColumnType,
    Length,
    Revision,
    SheetDrafter,
    SheetLimits,
    Source,
    SourceGatherer,
    Version,
    VersionStatus,
)
from app.artifacts.sheet_drafting import MAX_CELL_CHARS, sheet_schema
from app.core.db import SessionFactory
from tests.answers.sources import SHAREABLE_TEXT, START, Sources, stored_meeting
from tests.llm.scripted_model import Request, ScriptedModel

REQUESTED_AT = START + timedelta(hours=1)

COLUMNS = (
    Column("Plan", ColumnType.TEXT, "The plan's name"),
    Column("Seats", ColumnType.NUMBER, "Seats quoted"),
    Column("Price per seat", ColumnType.CURRENCY, "Monthly price per seat"),
    Column("Monthly total", ColumnType.CURRENCY, "Seats times price per seat"),
    Column("Tier", ColumnType.ENUM, "Size of the deal", ("Small", "Large")),
    Column("Agreed", ColumnType.BOOLEAN, "Whether the client agreed"),
)


def artifact(sources: Sources, *ticked: Source, columns: tuple[Column, ...] = COLUMNS) -> Artifact:
    return Artifact(
        id=uuid4(),
        meeting_id=sources.meeting_id,
        requested_by="Asha",
        request=ArtifactRequest(
            ArtifactKind.SPREADSHEET,
            "Compare the plans we discussed",
            Length.STANDARD,
            frozenset(ticked or {Source.TRANSCRIPT, Source.SHAREABLE}),
            columns,
        ),
        created_at=REQUESTED_AT,
        versions=(Version(1, VersionStatus.WRITING, REQUESTED_AT),),
    )


KEYS = ("c1", "c2", "c3", "c4", "c5", "c6")


def sheet(
    rows: list[list[str]],
    *,
    formula: str = "=[Seats]*[Price per seat]",
    total: str = "sum",
    notes: list[str] | None = None,
    totals: tuple[str, ...] = ("none", "sum", "sum", "", "none", "none"),
) -> dict[str, Any]:
    """The model's answer, keyed by column as its schema requires."""
    plans = [{"formula": "", "total": t} for t in totals]
    plans[3] = {"formula": formula, "total": total}
    return {
        "title": "Plan Comparison: Acme",
        "subtitle": "",
        "rows_are": "One plan quoted",
        "columns": dict(zip(KEYS, plans, strict=True)),
        "rows": [dict(zip(KEYS, row, strict=True)) for row in rows],
        "notes": notes or [],
        "sources": ["T", "P1", "P9"],
    }


def answering(*answers: dict[str, Any]) -> ScriptedModel:
    queue = list(answers)

    def script(_request: Request) -> dict[str, Any]:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return ScriptedModel(script)


def drafter(model: ScriptedModel, sources: Sources, **limits: Any) -> SheetDrafter:
    return SheetDrafter(
        model, SourceGatherer(sources.transcripts, sources.materials), SheetLimits(**limits)
    )


SAID = "Enterprise is 40 lakh for 20 seats. Acme agreed."


async def test_the_model_reads_the_columns_and_the_sources(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]]))

    await drafter(model, sources).draft(artifact(sources))

    [request] = model.requests
    assert '"name": "Tier"' in request.prompt
    assert '"options": [\n   "Small",\n   "Large"\n  ]' in request.prompt
    assert SHAREABLE_TEXT in request.prompt
    assert SAID in request.prompt
    assert request.prompt.index("<columns>") < request.prompt.index("<passages>")
    assert "What one row stands for" in request.system


async def test_the_materials_are_searched_for_what_each_column_holds(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]]))

    await drafter(model, sources).draft(artifact(sources))

    [query] = sources.knowledge_base.queries
    assert query.startswith("Compare the plans we discussed\n")
    assert "Price per seat: Monthly price per seat" in query


async def test_the_sheet_keeps_the_requesters_columns_and_computes_with_formulas(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "20", "₹40 lakh", "₹8 crore", "large", "yes"]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    [table] = draft.blocks
    assert table.kind is BlockKind.SHEET
    assert table.text == "One plan quoted"
    assert table.rows == (
        ("Plan", "Seats", "Price per seat", "Monthly total", "Tier", "Agreed"),
        ("Enterprise", "20", "₹40 lakh", "", "Large", "Yes"),
    )
    assert table.formulas == ("", "", "", "=[Seats]*[Price per seat]", "", "")
    assert table.unsupported == ()
    assert table.sources == ("transcript", "P1")


async def test_a_total_is_kept_only_where_it_means_something(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].totals == ("", "sum", "sum", "sum", "", "")


async def test_values_no_source_states_are_flagged_and_bad_options_left_empty(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "25", "₹45 lakh", "", "Medium", "Maybe"]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    [table] = draft.blocks
    assert table.rows[1] == ("Enterprise", "25", "₹45 lakh", "", "", "")
    assert table.unsupported == ("25", "₹45 lakh")
    assert draft.unsupported_figures == 2


async def test_a_sheet_without_columns_is_refused(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([]))

    with pytest.raises(ArtifactWriteRefusedError, match="at least one column"):
        await drafter(model, sources).draft(artifact(sources, columns=()))
    assert model.requests == []


async def test_a_revision_rebuilds_the_whole_sheet_from_the_current_one(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    row = ["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]
    first = await drafter(answering(sheet([row])), sources).draft(artifact(sources))
    original = artifact(sources)
    revised = Artifact(
        id=original.id,
        meeting_id=original.meeting_id,
        requested_by="Asha",
        request=original.request,
        created_at=REQUESTED_AT,
        versions=(
            Version(1, VersionStatus.READY, REQUESTED_AT, title=first.title),
            Version(2, VersionStatus.WRITING, REQUESTED_AT, change="Add a note on seats"),
        ),
    )
    revision = Revision(
        change="Add a note on seats",
        revises=1,
        blocks=first.blocks,
        passages=first.passages,
        requested_at=REQUESTED_AT,
    )
    model = answering(sheet([row], notes=["Seats are as quoted on the call."]))

    draft = await drafter(model, sources).draft(revised, revision)

    [request] = model.requests
    assert "This is a Revision" in request.system
    assert '"c4": {\n   "formula": "=[Seats]*[Price per seat]"' in request.prompt
    assert '"c1": "Enterprise"' in request.prompt
    assert '"rows_are": "One plan quoted"' in request.prompt
    assert "Add a note on seats" in request.prompt
    assert draft.blocks[1].items == ("Seats are as quoted on the call.",)


# The answer's shape: built from the columns, so none can be lost or shifted.


def test_the_schema_requires_a_field_for_every_column_and_no_other() -> None:
    schema = to_strict_json_schema(sheet_schema(COLUMNS))

    row = schema["$defs"]["SheetRow"]
    plan = schema["$defs"]["SheetColumns"]
    assert row["required"] == list(KEYS) == plan["required"]
    assert row["additionalProperties"] is False
    assert plan["additionalProperties"] is False
    assert [plan["properties"][key]["description"] for key in KEYS] == [c.name for c in COLUMNS]
    assert row["properties"]["c5"]["enum"] == ["Small", "Large", ""]
    assert row["properties"]["c6"]["enum"] == ["Yes", "No", ""]
    assert "enum" not in row["properties"]["c3"]


def test_an_answer_missing_a_column_or_adding_one_does_not_validate() -> None:
    schema = sheet_schema(COLUMNS)
    whole = sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]])
    missing = deepcopy(whole)
    del missing["rows"][0]["c3"]
    added = deepcopy(whole)
    added["columns"]["c7"] = {"formula": "", "total": "none"}

    schema.model_validate(whole)
    with pytest.raises(ValidationError):
        schema.model_validate(missing)
    with pytest.raises(ValidationError):
        schema.model_validate(added)


async def test_each_value_lands_in_its_own_column_whatever_order_it_comes_in(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    answer = sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]])
    answer["rows"] = [dict(reversed(list(answer["rows"][0].items())))]
    answer["columns"] = dict(reversed(list(answer["columns"].items())))

    draft = await drafter(answering(answer), sources).draft(artifact(sources))

    assert draft.blocks[0].rows[1] == ("Enterprise", "20", "₹40 lakh", "", "Large", "Yes")
    assert draft.blocks[0].formulas[3] == "=[Seats]*[Price per seat]"


async def test_the_prompt_gives_each_column_its_key(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([]))

    await drafter(model, sources).draft(artifact(sources))

    [request] = model.requests
    assert '"key": "c1",\n  "name": "Plan"' in request.prompt
    assert '"key": "c6",\n  "name": "Agreed"' in request.prompt
    assert request.schema.model_fields.keys() >= {"columns", "rows", "rows_are"}


# Rows: as many as the sources hold, none twice, no made-up totals.


async def test_every_row_the_sources_support_is_kept_however_many(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    rows = [[f"Plan {n}", "", "", "", "", ""] for n in range(500)]
    model = answering(sheet(rows))

    draft = await drafter(model, sources).draft(artifact(sources))

    [table] = draft.blocks
    assert [row[0] for row in table.rows[1:]] == [f"Plan {n}" for n in range(500)]
    [request] = model.requests
    assert "At most" not in request.system
    assert request.max_output_tokens == SheetLimits().max_output_tokens == 128_000


async def test_repeated_and_empty_rows_are_dropped(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    row = ["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]
    computed_only = ["", "", "", "₹8 crore", "", ""]
    model = answering(sheet([row, ["", "", "", "", "", ""], row, computed_only]))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].rows[1:] == (tuple(row),)


async def test_a_total_row_the_model_wrote_is_dropped_as_the_sheet_totals_itself(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    row = ["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]
    plan = ["Total Care Plan", "20", "₹40 lakh", "", "Large", "Yes"]
    model = answering(sheet([row, plan, ["Grand total:", "20", "", "", "", ""]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].rows[1:] == (tuple(row), tuple(plan))


async def test_a_row_named_total_stays_when_the_sheet_has_no_totals(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    rows = [["Total care plan", "20", "", "", "", ""]]
    none = ("none",) * 6
    model = answering(sheet(rows, formula="", total="none", totals=none))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].rows[1][0] == "Total care plan"
    assert draft.blocks[0].totals == ("",) * 6


async def test_nothing_to_build_from_gives_an_empty_sheet_with_the_reason(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Hello, can everyone hear me?")
    model = answering(sheet([], notes=["The call did not discuss any plans."]))

    draft = await drafter(model, sources).draft(artifact(sources))

    table, notes = draft.blocks
    assert table.rows == (tuple(c.name for c in COLUMNS),)
    assert notes.items == ("The call did not discuss any plans.",)


# Values: tidied to their type, checked, never miscounted.


async def test_a_column_mixing_currencies_is_not_totalled(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Enterprise is ₹40 lakh, Starter is $900.")
    model = answering(
        sheet(
            [["Enterprise", "", "₹40 lakh", "", "", ""], ["Starter", "", "$900", "", "", ""]],
            formula="",
            total="none",
        )
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    table, notes = draft.blocks
    assert table.totals[2] == ""
    assert "“Price per seat” holds more than one currency, so it is not totalled." in notes.items


async def test_a_computed_amount_over_more_than_one_currency_is_not_totalled(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(
        session_factory, "Enterprise is ₹40 lakh for 20 seats, Starter is $900 for 4 seats."
    )
    model = answering(
        sheet([["Enterprise", "20", "₹40 lakh", "", "", ""], ["Starter", "4", "$900", "", "", ""]])
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    table, notes = draft.blocks
    assert table.totals[3] == ""
    assert "“Monthly total” holds more than one currency, so it is not totalled." in notes.items


async def test_a_value_calculations_cant_read_is_named_in_a_note(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Enterprise is 40 to 45 lakh for 20 seats.")
    model = answering(sheet([["Enterprise", "20", "₹40 to 45 lakh", "", "", ""]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    _, notes = draft.blocks
    assert (
        "“Price per seat” has 1 value that isn't a single amount, such as “₹40 to 45 lakh”: "
        "calculations and totals leave it out." in notes.items
    )


async def test_a_value_nothing_calculates_with_needs_no_note(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Enterprise is 40 to 45 lakh for 20 seats.")
    model = answering(
        sheet(
            [["Enterprise", "20", "₹40 to 45 lakh", "", "", ""]],
            formula="",
            total="none",
            totals=("none", "sum", "none", "", "none", "none"),
        )
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    assert [block.kind for block in draft.blocks] == [BlockKind.SHEET]


DISCOUNTS = (
    Column("Plan", ColumnType.TEXT, "The plan's name"),
    Column("Discount", ColumnType.PERCENTAGE, "Discount offered"),
)


async def test_a_bare_percentage_is_read_the_way_the_sources_state_it(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(
        session_factory, "Enterprise gets a 10% discount and Starter gets 12.5 percent."
    )
    plan = {"formula": "", "total": "none"}
    model = answering(
        {
            "title": "Discounts",
            "subtitle": "",
            "rows_are": "One plan",
            "columns": {"c1": plan, "c2": plan},
            "rows": [{"c1": "Enterprise", "c2": "0.1"}, {"c1": "Starter", "c2": "12.5"}],
            "notes": [],
            "sources": ["T"],
        }
    )

    draft = await drafter(model, sources).draft(artifact(sources, columns=DISCOUNTS))

    [table] = draft.blocks
    assert table.rows[1:] == (("Enterprise", "10%"), ("Starter", "12.5%"))
    assert table.unsupported == ()


async def test_markup_and_runaway_text_are_tidied_out_of_cells(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    long = "word " * 1_000
    model = answering(
        sheet([["**Enterprise**\n plan", "", "", "", "", ""], [long, "", "", "", "", ""]])
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    rows = draft.blocks[0].rows
    assert rows[1][0] == "Enterprise plan"
    assert len(rows[2][0]) == MAX_CELL_CHARS


async def test_a_computed_columns_typed_values_are_dropped(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(sheet([["Enterprise", "20", "₹40 lakh", "₹99 crore", "Large", "Yes"]]))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].rows[1][3] == ""
    assert "₹99 crore" not in draft.blocks[0].unsupported


# Formulas: only the broken ones go back, alone.


async def test_a_broken_formula_alone_is_sent_back_with_the_reason(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    row = ["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]
    model = answering(
        sheet([row], formula="=B2*C2"), {"c4": {"formula": "=[Seats]*[Price per seat]"}}
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    first, fixing = model.requests
    assert "correct the formulas" not in first.system
    assert "Monthly total (c4): The formula has something not allowed" in fixing.system
    assert '"c4": "=B2*C2"' in fixing.prompt
    assert SAID not in fixing.prompt
    assert list(fixing.schema.model_fields) == ["c4"]
    assert fixing.max_output_tokens < 1_000
    assert draft.blocks[0].formulas[3] == "=[Seats]*[Price per seat]"
    assert draft.blocks[0].rows[1] == tuple(row)


async def test_a_formula_still_broken_after_fixing_fails_saying_which(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(
        sheet([["Enterprise", "", "", "", "", ""]], formula='=INDIRECT("B2")'),
        {"c4": {"formula": "=HYPERLINK([Plan])"}},
    )

    with pytest.raises(ArtifactWriteRefusedError, match="“Monthly total”"):
        await drafter(model, sources).draft(artifact(sources))
    assert len(model.requests) == 2


async def test_a_formula_that_cant_be_fixed_leaves_its_column_empty_saying_so(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(
        sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]], formula="=Sheet2!A1"),
        {"c4": {"formula": ""}},
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    table, notes = draft.blocks
    assert table.formulas[3] == ""
    assert notes.items == ("“Monthly total” could not be calculated, so it is left empty.",)


@pytest.mark.parametrize(
    ("formula", "problem"),
    [
        ('="Monthly"', "It reads no other column."),
        ("=[Monthly total]*2", "can't refer to its own column"),
        ("=[Seats]*[Discount]", "column that doesn't exist: [Discount]"),
        ("=SUM([Seats];[Price per seat])", "something not allowed"),
        ("=NOW()", "function that isn't allowed: NOW"),
        ("=([Seats]*2", "brackets don't match"),
    ],
)
async def test_each_kind_of_broken_formula_is_caught(
    session_factory: SessionFactory, formula: str, problem: str
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(
        sheet([["Enterprise", "20", "₹40 lakh", "", "Large", "Yes"]], formula=formula),
        {"c4": {"formula": "=[Seats]*[Price per seat]"}},
    )

    await drafter(model, sources).draft(artifact(sources))

    assert problem in model.requests[1].system


async def test_formulas_in_a_circle_are_all_sent_back(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    answer = sheet([["Enterprise", "", "", "", "", ""]], formula="=[Seats]*2")
    answer["columns"]["c2"]["formula"] = "=[Monthly total]/2"
    model = answering(
        answer, {"c2": {"formula": ""}, "c4": {"formula": "=[Seats]*[Price per seat]"}}
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    assert list(model.requests[1].schema.model_fields) == ["c2", "c4"]
    assert "depend on each other in a circle" in model.requests[1].system
    assert draft.blocks[0].formulas[1] == ""
    assert draft.blocks[0].formulas[3] == "=[Seats]*[Price per seat]"


async def test_currencies_mixed_behind_another_formula_still_stop_the_total(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Enterprise is ₹40 lakh, Starter is $900.")
    columns = (
        Column("Price", ColumnType.CURRENCY, "Price"),
        Column("Amount", ColumnType.CURRENCY, "Twice the price"),
        Column("With tax", ColumnType.CURRENCY, "Amount with tax"),
    )
    answer = {
        "title": "Prices",
        "subtitle": "",
        "rows_are": "One plan",
        "columns": {
            "c1": {"formula": "", "total": "none"},
            "c2": {"formula": "=[Price]*2", "total": "none"},
            "c3": {"formula": "=[Amount]*1.18", "total": "sum"},
        },
        "rows": [{"c1": "₹40 lakh", "c2": "", "c3": ""}, {"c1": "$900", "c2": "", "c3": ""}],
        "notes": [],
        "sources": ["T"],
    }

    draft = await drafter(answering(answer), sources).draft(artifact(sources, columns=columns))

    assert draft.blocks[0].totals[2] == ""
