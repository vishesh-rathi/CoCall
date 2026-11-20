from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

from docx import Document

from cocall.export import CleanExport, CleanTurn, to_docx


def test_the_docx_has_a_heading_per_turn_with_speaker_and_time_then_its_text() -> None:
    export = CleanExport(
        meeting_id=uuid4(),
        started_at=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        turns=(
            CleanTurn(
                "Asha Rao", timedelta(0), "Per seat 1,200 rupees hai.", "It is 1,200 rupees."
            ),
            CleanTurn("Ben Cole", timedelta(seconds=65), "Okay, 40 seats."),
        ),
    )

    document = Document(BytesIO(to_docx(export)))

    shown = [(p.style.name if p.style else None, p.text) for p in document.paragraphs]
    assert shown == [
        ("Title", "Clean Export"),
        ("Normal", "Meeting started 2026-11-20 10:00 UTC"),
        ("Heading 2", "Asha Rao · 00:00:00"),
        ("Normal", "Per seat 1,200 rupees hai."),
        ("Normal", "English: It is 1,200 rupees."),
        ("Heading 2", "Ben Cole · 00:01:05"),
        ("Normal", "Okay, 40 seats."),
    ]
