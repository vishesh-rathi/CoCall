"""A Clean Export written out as Markdown or DOCX, with a speaker and time heading per turn."""

from datetime import datetime, timedelta
from io import BytesIO

from docx import Document

from cocall.export.model import CleanExport, CleanTurn

TITLE = "Clean Export"
TRANSLATION_LABEL = "English:"


def to_markdown(export: CleanExport) -> str:
    lines = [f"# {TITLE}", ""]
    if export.started_at is not None:
        lines += [_started(export.started_at), ""]
    for turn in export.turns:
        lines += [f"## {_heading(turn)}", "", turn.text, ""]
        if turn.translation is not None:
            lines += [f"*{TRANSLATION_LABEL}* {turn.translation}", ""]
    return "\n".join(lines[:-1]) + "\n"


def to_docx(export: CleanExport) -> bytes:
    document = Document()
    document.add_heading(TITLE, level=0)
    if export.started_at is not None:
        document.add_paragraph(_started(export.started_at))
    for turn in export.turns:
        document.add_heading(_heading(turn), level=2)
        document.add_paragraph(turn.text)
        if turn.translation is not None:
            translation = document.add_paragraph()
            translation.add_run(TRANSLATION_LABEL).italic = True
            translation.add_run(f" {turn.translation}")
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def _started(started_at: datetime) -> str:
    return f"Meeting started {started_at:%Y-%m-%d %H:%M} UTC"


def _heading(turn: CleanTurn) -> str:
    return f"{turn.speaker} · {_clock(turn.offset)}"


def _clock(offset: timedelta) -> str:
    seconds = int(offset.total_seconds())
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
