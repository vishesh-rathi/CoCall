import re

from app.export.document import (
    MEETING_LINK,
    NOTHING_SAID,
    TITLE,
    TRANSLATION_LABEL,
    detail_rows,
    transcript_sections,
)
from app.export.model import TranscriptExport

_MARKUP = re.compile(r"([\\`*_\[\]<>#|~])")
"""The characters that would make text a heading, emphasis, link, code, table or HTML."""


def _text(value: str) -> str:
    """What someone said or typed, shown as text: on one line, every markup character escaped.
    Names and words come from the call's participants, so none may become a link or HTML in
    whatever opens the file."""
    return _MARKUP.sub(r"\\\1", " ".join(value.split()))


def to_markdown(export: TranscriptExport) -> bytes:
    lines = [f"# {TITLE}", ""]
    lines += [
        f"- **{label}:** {value if label == MEETING_LINK else _text(value)}"
        for label, value in detail_rows(export)
    ] + [""]
    for section in transcript_sections(export):
        lines += [f"## {section.heading}", ""]
        for turn in section.turns:
            lines += [f"### {_text(turn.speaker)}", ""]
            for utterance in turn.utterances:
                lines += [f"**{utterance.time}** {_text(utterance.text)}", ""]
                if utterance.translation is not None:
                    lines += [f"> *{TRANSLATION_LABEL}* {_text(utterance.translation)}", ""]
        if not section.turns:
            lines += [NOTHING_SAID, ""]
    return ("\n".join(lines[:-1]) + "\n").encode()
