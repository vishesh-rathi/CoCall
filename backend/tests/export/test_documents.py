from dataclasses import replace
from datetime import datetime
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfReader

from app.export import ExportEntry, TranscriptExport
from app.export.document import AI_NOTE
from app.export.markdown import to_markdown
from app.export.pdf import _MUTED, _TIME_MM, _Document, to_pdf  # pyright: ignore[reportPrivateUsage]
from app.export.word import to_docx
from app.transcript.model import Script
from tests.export.conftest import DETAILS, EXPORTED_AT, START, options


def an_export(
    *entries: ExportEntry, scripts: tuple[Script, ...] = (Script.NATIVE,), translation: bool = False
) -> TranscriptExport:
    return TranscriptExport(
        DETAILS,
        options(*scripts, translation=translation),
        EXPORTED_AT,
        entries,
        ("en-IN", "hi-IN"),
    )


def entry(speaker: str, at: datetime, native: str, translation: str | None = None) -> ExportEntry:
    return ExportEntry(speaker, speaker, at, {Script.NATIVE: native}, translation)


SPOKEN = an_export(
    entry("Asha Rao", START, "Welcome, everyone."),
    entry("Asha Rao", START.replace(second=37), "ये सिर्फ testing के लिए है।"),
    entry("Ben Cole", START.replace(minute=36, second=22), "Per seat 1,200 rupees?"),
)


def test_markdown_states_the_meeting_then_each_speakers_lines_with_their_times() -> None:
    assert to_markdown(SPOKEN).decode() == (
        "# Meeting Transcription\n"
        "\n"
        "- **Platform:** Google Meet\n"
        "- **Meeting link:** https://meet.google.com/abc-defg-hij\n"
        "- **Started:** 20-Nov-2026 05:03:26 PM\n"
        "- **Ended:** 20-Nov-2026 05:15:30 PM\n"
        "- **Duration:** 12 min\n"
        "- **Owner:** Asha Rao\n"
        "- **Participants:** Asha Rao, Ben Cole\n"
        "- **Languages:** English, Hindi\n"
        "- **Transcripts:** Native script\n"
        "- **Exported:** 20-Nov-2026 06:10:00 PM\n"
        f"- **Note:** {AI_NOTE}\n"
        "\n"
        "## Native transcript\n"
        "\n"
        "### Asha Rao\n"
        "\n"
        "**20-Nov-2026 05:03:26 PM** Welcome, everyone.\n"
        "\n"
        "**20-Nov-2026 05:03:37 PM** ये सिर्फ testing के लिए है।\n"
        "\n"
        "### Ben Cole\n"
        "\n"
        "**20-Nov-2026 05:06:22 PM** Per seat 1,200 rupees?\n"
    )


def test_markdown_shows_what_participants_typed_or_said_as_text_never_as_markup() -> None:
    """A display name or a sentence is the participants' own: in the export it must not become
    a heading, a link or HTML in whatever opens the file."""
    hostile = an_export(
        entry(
            "x\n\n# [Sign in again](https://evil.example)", START, "<img src=x onerror=alert(1)>"
        ),
        entry("Ben *Cole*", START.replace(second=9), "Use `rm -rf` | see [docs](javascript:x)"),
    )

    markdown = to_markdown(hostile).decode()

    # Each name is one heading line, every markup character escaped.
    assert "### x \\# \\[Sign in again\\](https://evil.example)\n" in markdown
    assert "### Ben \\*Cole\\*\n" in markdown
    assert " \\<img src=x onerror=alert(1)\\>\n" in markdown
    assert " Use \\`rm -rf\\` \\| see \\[docs\\](javascript:x)\n" in markdown
    # The meeting link stays as it is, so it can be copied.
    assert "- **Meeting link:** https://meet.google.com/abc-defg-hij\n" in markdown


def test_a_translation_follows_its_utterance() -> None:
    translated = an_export(
        entry("Asha Rao", START, "Per seat 1,200 hai.", "It is 1,200 per seat."),
        translation=True,
    )

    markdown = to_markdown(translated).decode()

    assert "- **Translation:** English, below each Utterance\n" in markdown
    assert markdown.endswith(
        "**20-Nov-2026 05:03:26 PM** Per seat 1,200 hai.\n\n> *English:* It is 1,200 per seat.\n"
    )


def test_a_meeting_where_nothing_was_said_says_so() -> None:
    assert (
        to_markdown(an_export())
        .decode()
        .endswith("## Native transcript\n\nNothing was said in this meeting.\n")
    )


def test_the_docx_has_the_title_details_and_each_utterance() -> None:
    document = Document(BytesIO(to_docx(SPOKEN)))

    details = [[cell.text for cell in row.cells] for row in document.tables[0].rows]
    shown = [(p.style.name if p.style else None, p.text) for p in document.paragraphs]
    assert shown[0] == ("Title", "Meeting Transcription")
    assert ["Owner", "Asha Rao"] in details
    assert ["Started", "20-Nov-2026 05:03:26 PM"] in details
    assert [text for _, text in shown[2:]] == [
        "Asha Rao",
        "20-Nov-2026 05:03:26 PM\tWelcome, everyone.",
        "20-Nov-2026 05:03:37 PM\tये सिर्फ testing के लिए है।",
        "Ben Cole",
        "20-Nov-2026 05:06:22 PM\tPer seat 1,200 rupees?",
    ]


def test_the_pdf_has_the_title_details_and_each_utterance() -> None:
    reader = PdfReader(BytesIO(to_pdf(SPOKEN)))

    text = "\n".join(page.extract_text() for page in reader.pages)
    assert reader.metadata is not None and reader.metadata.title == "Meeting Transcription"
    for expected in (
        "Meeting Transcription",
        "Asha Rao",
        "20-Nov-2026 05:06:22 PM",
        "Per seat 1,200 rupees?",
    ):
        assert expected in text


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("ٹھیک ہے، کل ملتے ہیں", id="Urdu"),
        pytest.param("ᱡᱚᱦᱟᱨ ᱾", id="Santali"),
        pytest.param("ꯍꯥꯌ ꯫", id="Manipuri"),
        pytest.param("नमस्ते।", id="Hindi"),
    ],
)
def test_the_pdf_can_draw_every_letter(text: str, caplog: pytest.LogCaptureFixture) -> None:
    pdf = _Document()
    pdf.add_page()
    pdf.style(10, _MUTED)
    pdf.multi_cell(0, 5, text)

    pdf.output()

    assert "missing the following glyphs" not in caplog.text


def test_a_long_pdf_numbers_its_pages() -> None:
    long = an_export(
        *(
            entry("Asha Rao", START, f"Point {i}. " + "baat aage badhate hain " * 12)
            for i in range(150)
        )
    )

    reader = PdfReader(BytesIO(to_pdf(long)))

    pages = len(reader.pages)
    assert pages > 1
    assert f"Page {pages} of {pages}" in reader.pages[-1].extract_text()


def test_two_people_of_one_name_are_not_run_together() -> None:
    said = {Script.NATIVE: "Hello."}
    export = an_export(ExportEntry("1", "Ravi", START, said), ExportEntry("2", "Ravi", START, said))

    assert to_markdown(export).decode().count("### Ravi") == 2


def test_both_transcripts_come_in_sections_of_their_own() -> None:
    both = an_export(
        ExportEntry(
            "asha",
            "Asha Rao",
            START,
            {Script.NATIVE: "ये टेस्टिंग है।", Script.CODE_MIXED: "Ye testing hai."},
        ),
        scripts=(Script.NATIVE, Script.CODE_MIXED),
    )

    markdown = to_markdown(both).decode()

    assert "- **Transcripts:** Native script, then Code-mixed (Latin script)\n" in markdown
    assert markdown.endswith(
        "## Native transcript\n\n### Asha Rao\n\n**20-Nov-2026 05:03:26 PM** ये टेस्टिंग है।\n\n"
        "## Code-mixed transcript\n\n### Asha Rao\n\n**20-Nov-2026 05:03:26 PM** Ye testing hai.\n"
    )
    headings = [
        p.text
        for p in Document(BytesIO(to_docx(both))).paragraphs
        if p.style and p.style.name == "Heading 1"
    ]
    assert headings == ["Native transcript", "Code-mixed transcript"]
    pdf = PdfReader(BytesIO(to_pdf(both)))
    assert "Code-mixed transcript" in pdf.pages[-1].extract_text()


def test_the_widest_time_fits_the_pdfs_time_column() -> None:
    pdf = _Document()
    pdf.add_page()
    pdf.style(8.5, _MUTED)

    assert pdf.get_string_width("28-Nov-2026 08:58:58 PM") < _TIME_MM - 2


def test_the_meeting_link_is_exported_without_a_passcode() -> None:
    zoom = replace(DETAILS, url="https://acme.zoom.us/j/81234567890?pwd=s3cretPasscode#success")

    exported = to_markdown(replace(SPOKEN, details=zoom)).decode()

    assert "- **Meeting link:** https://acme.zoom.us/j/81234567890\n" in exported
    assert "s3cretPasscode" not in exported


def test_control_characters_pasted_into_chat_break_no_format() -> None:
    pasted = an_export(entry("Asha\x1f Rao", START, "One\x0b two\x00.", "Three\x08."))

    document = Document(BytesIO(to_docx(pasted)))

    assert "20-Nov-2026 05:03:26 PM\tOne two." in [p.text for p in document.paragraphs]
    assert to_pdf(pasted)
    assert "\x0b" not in to_markdown(pasted).decode()


def test_a_character_no_font_has_is_drawn_as_missing_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    content = to_pdf(an_export(entry("田中", START, "你好 नमस्ते 😀\ufe0f")))

    text = "".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
    # The name twice (it is also among the participants), the greeting and the emoji.
    assert text.count("\ufffd") == 7
    assert "7 characters no bundled font can draw" in caplog.text
    assert "missing the following glyphs" not in caplog.text
    assert "田" not in caplog.text


def test_an_export_cleaned_only_in_part_says_so() -> None:
    whole = entry("Asha Rao", START, "Welcome.")
    part = an_export(whole, replace(whole, uncleaned=True))

    assert "1 of 2 Utterances are shown as spoken" in to_markdown(part).decode()
    assert "shown as spoken" not in to_markdown(an_export(whole)).decode()
