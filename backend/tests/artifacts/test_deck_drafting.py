"""Writing a Deck: slides in fixed layouts, checked like a document's blocks, within the Length's
ceiling or following an Outline (ADR 0021, ticket 47)."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from openai.lib._pydantic import to_strict_json_schema

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    ArtifactWriteRefusedError,
    BlockKind,
    ChartKind,
    DeckDrafter,
    DeckLimits,
    Length,
    Outline,
    Revision,
    SlideLayout,
    Source,
    SourceGatherer,
    Version,
    VersionStatus,
)
from app.artifacts.deck_drafting import _ModelDeck  # pyright: ignore[reportPrivateUsage]
from app.core.db import SessionFactory
from tests.answers.sources import SHAREABLE_TEXT, START, Sources, stored_meeting
from tests.llm.scripted_model import Request, ScriptedModel

REQUESTED_AT = START + timedelta(hours=1)
SAID = "Enterprise is 40 lakh for 20 seats. Acme agreed to a pilot in January."
OUTLINE = Outline("outline.md", "1. Where Acme is today\n2. Pricing\n3. Next steps")


def artifact(
    sources: Sources,
    *ticked: Source,
    length: Length = Length.SHORT,
    outline: Outline | None = None,
) -> Artifact:
    return Artifact(
        id=uuid4(),
        meeting_id=sources.meeting_id,
        requested_by="Asha",
        request=ArtifactRequest(
            ArtifactKind.DECK,
            "A proposal deck for Acme",
            length,
            frozenset(ticked or {Source.TRANSCRIPT, Source.SHAREABLE}),
            outline=outline,
        ),
        created_at=REQUESTED_AT,
        versions=(Version(1, VersionStatus.WRITING, REQUESTED_AT),),
    )


def slide(layout: str = "bullets", **fields: Any) -> dict[str, Any]:
    """A slide as the model writes one: every field present, those its layout skips empty."""
    return {
        "layout": layout,
        "title": "The Pilot Starts in January",
        "lead": "",
        "points": [],
        "columns": [],
        "figures": [],
        "rows": [],
        "chart": "none",
        "quote": "",
        "speaker": "",
        "notes": "",
        "covered": True,
        "sources": ["T"],
    } | fields


def deck(*slides: dict[str, Any], outline_slides: int = 0) -> dict[str, Any]:
    return {
        "title": "Fleet Telematics Proposal for Acme",
        "subtitle": "",
        "outline_slides": outline_slides,
        "slides": list(slides),
    }


def answering(*answers: dict[str, Any]) -> ScriptedModel:
    queue = list(answers)

    def script(_request: Request) -> dict[str, Any]:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return ScriptedModel(script)


def drafter(model: ScriptedModel, sources: Sources, **limits: Any) -> DeckDrafter:
    return DeckDrafter(
        model, SourceGatherer(sources.transcripts, sources.materials), DeckLimits(**limits)
    )


def test_the_answer_schema_is_strict_json_schema() -> None:
    schema = to_strict_json_schema(_ModelDeck)

    assert schema["additionalProperties"] is False


async def test_the_model_reads_the_sources_and_its_slide_ceiling(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(slide(points=["Pilot with 20 seats"])))

    await drafter(model, sources).draft(artifact(sources, length=Length.STANDARD))

    [request] = model.requests
    assert SAID in request.prompt
    assert SHAREABLE_TEXT in request.prompt
    assert "at most 12 slides" in request.system
    assert "<outline>" not in request.prompt
    assert request.max_output_tokens == 1_000 + 12 * 1_500


async def test_each_slide_becomes_a_checked_block(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(
        deck(
            slide(
                "key_figures",
                title="The Deal in Numbers.",
                figures=[
                    {"value": "₹40 lakh", "label": "Annual contract"},
                    {"value": "₹45 lakh", "label": "Renewal"},
                ],
                notes="Walk through the\nnumbers.",
                sources=["T", "P1", "P9"],
            )
        )
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    [block] = draft.blocks
    assert block.kind is BlockKind.SLIDE
    assert block.slide is not None
    assert block.slide.layout is SlideLayout.KEY_FIGURES
    assert block.text == block.slide.title == "The Deal in Numbers"
    assert block.slide.notes == "Walk through the numbers."
    assert block.sources == ("transcript", "P1")
    assert block.unsupported == ("₹45 lakh",)
    assert draft.unsupported_figures == 1


async def test_a_charts_values_are_checked_as_figures(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    rows = [["Plan", "Price (₹ lakh)"], ["Enterprise", "40"], ["Growth", "25"]]
    model = answering(deck(slide("chart", rows=rows, chart="column")))

    draft = await drafter(model, sources).draft(artifact(sources))

    [block] = draft.blocks
    assert block.slide is not None
    assert block.slide.chart is ChartKind.COLUMN
    assert block.unsupported == ("25",)


async def test_a_chart_that_cant_be_drawn_falls_back_to_a_table(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    rows = [["Plan", "Price"], ["Enterprise", "to be confirmed"]]
    model = answering(deck(slide("chart", rows=rows, chart="bar", points=["Ignored"])))

    draft = await drafter(model, sources).draft(artifact(sources))

    [block] = draft.blocks
    assert block.slide is not None
    assert block.slide.layout is SlideLayout.TABLE
    assert block.slide.chart is None
    assert block.slide.rows == (("Plan", "Price"), ("Enterprise", "to be confirmed"))
    assert block.slide.points == ()


async def test_a_doughnut_of_more_than_one_series_becomes_columns(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    rows = [["Plan", "Price", "Seats"], ["Enterprise", "40", "20"]]
    model = answering(deck(slide("chart", rows=rows, chart="doughnut")))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].slide is not None
    assert draft.blocks[0].slide.chart is ChartKind.COLUMN


async def test_a_layout_missing_its_content_becomes_bullets_keeping_what_was_written(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(
        deck(
            slide(
                "two_columns",
                columns=[{"heading": "Today", "points": ["Manual logs", "Six weeks"]}],
            )
        )
    )

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].slide is not None
    assert draft.blocks[0].slide.layout is SlideLayout.BULLETS
    assert draft.blocks[0].slide.points == ("**Today:** Manual logs; Six weeks",)


async def test_a_deck_past_its_ceiling_fails_saying_so(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(*(slide(points=[f"Point {n}"]) for n in range(7))))

    with pytest.raises(ArtifactWriteRefusedError, match="into 6 slides"):
        await drafter(model, sources).draft(artifact(sources, length=Length.SHORT))


async def test_a_deck_with_nothing_on_its_slides_fails_saying_so(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(slide(title="", notes="Only notes")))

    with pytest.raises(ArtifactWriteRefusedError, match="nothing in the sources to put on"):
        await drafter(model, sources).draft(artifact(sources))


async def test_the_outline_is_given_as_instructions_not_as_a_source(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    outline = Outline("outline.md", "1. Pricing: ₹99 lakh example\n2. Next steps")
    model = answering(deck(slide(points=["Enterprise at ₹99 lakh"]), outline_slides=2))

    draft = await drafter(model, sources).draft(artifact(sources, outline=outline))

    [request] = model.requests
    assert "<outline>\n1. Pricing: ₹99 lakh example\n2. Next steps\n</outline>" in request.prompt
    assert request.prompt.index("</request>") < request.prompt.index("<outline>")
    assert "# Outline" in request.system
    assert "at most 20 slides" in request.system
    assert draft.blocks[0].unsupported == ("₹99 lakh",)


async def test_the_outline_is_searched_for_with_the_request(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(slide(points=["Pilot"]), outline_slides=3))

    await drafter(model, sources).draft(artifact(sources, outline=OUTLINE))

    [query] = sources.knowledge_base.queries
    assert query == f"A proposal deck for Acme\n{OUTLINE.text}"


async def test_an_outline_asking_for_too_many_slides_is_refused(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(outline_slides=24))

    with pytest.raises(ArtifactWriteRefusedError, match="asks for 24 slides"):
        await drafter(model, sources).draft(artifact(sources, outline=OUTLINE))


async def test_a_slide_the_sources_dont_cover_is_kept_only_when_an_outline_asks_for_it(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    uncovered = slide(title="Pricing Model", covered=False, points=["Made up"], sources=["T"])
    answer = deck(slide(points=["Pilot in January"]), uncovered, outline_slides=2)

    outlined = await drafter(answering(answer), sources).draft(artifact(sources, outline=OUTLINE))
    unasked = await drafter(answering(answer), sources).draft(artifact(sources))

    kept = outlined.blocks[1].slide
    assert kept is not None
    assert (kept.title, kept.covered, kept.points) == ("Pricing Model", False, ())
    assert outlined.blocks[1].sources == ()
    assert len(unasked.blocks) == 1


async def test_a_revision_rewrites_the_whole_deck_from_the_current_one(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    original = artifact(sources, outline=OUTLINE)
    first = await drafter(answering(deck(slide(points=["Pilot in January"]))), sources).draft(
        original
    )
    revised = Artifact(
        id=original.id,
        meeting_id=original.meeting_id,
        requested_by="Asha",
        request=original.request,
        created_at=REQUESTED_AT,
        versions=(
            Version(1, VersionStatus.READY, REQUESTED_AT, title=first.title),
            Version(2, VersionStatus.WRITING, REQUESTED_AT),
        ),
    )
    model = answering(deck(slide(points=["Pilot in January", "Review in February"])))
    revision = Revision(
        "Add the review", 1, first.blocks, first.passages, REQUESTED_AT + timedelta(minutes=5)
    )

    draft = await drafter(model, sources).draft(revised, revision)

    [request] = model.requests
    assert '"points": [\n    "Pilot in January"\n   ]' in request.prompt
    assert "<outline>" in request.prompt
    assert "This is a Revision" in request.system
    assert draft.blocks[0].slide is not None
    assert draft.blocks[0].slide.points == ("Pilot in January", "Review in February")


async def test_a_quote_slide_with_no_quote_leaves_no_empty_quotation(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    model = answering(deck(slide("quote", speaker="Priya", points=["Pilot agreed"])))

    draft = await drafter(model, sources).draft(artifact(sources))

    assert draft.blocks[0].slide is not None
    assert draft.blocks[0].slide.points == ("Pilot agreed",)


async def test_an_invented_figure_in_the_decks_title_is_counted(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, SAID)
    answer = deck(slide(points=["Pilot with 20 seats"])) | {"title": "A ₹90 Lakh Proposal"}

    draft = await drafter(answering(answer), sources).draft(artifact(sources))

    assert draft.unsupported_in_heading == ("₹90 Lakh",)
    assert draft.unsupported_figures == 1
