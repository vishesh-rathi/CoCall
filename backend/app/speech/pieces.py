"""An Utterance's text from the pieces it was sent to Sarvam in, when Sarvam couldn't hear it whole.

Sarvam punctuates each utterance it is sent as finished speech, so every piece comes back closed
with a full stop ("यह मीटिंग हम।"), whether the speaker ended a sentence there or only paused for
breath. Where the pipeline cut the speech is no evidence of a sentence ending; how long the
speaker paused there is. So a piece's closing full stop is kept only where they paused at least a
sentence's pause, and dropped where the cut fell mid-sentence. Question and exclamation marks are
kept: Sarvam hears those in the speaker's tone, not in where the audio stopped.

Not cleaning (ADR 0004): it takes back punctuation the pipeline's own cuts put there, nothing a
participant said.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from app.transcript.agent_name import bare_name, without_phantom_name

FULL_STOPS = frozenset(
    {
        ".",
        "\N{DEVANAGARI DANDA}",  # Hindi, Marathi, Bengali, Odia, Assamese, Sanskrit, ...
        "\N{DEVANAGARI DOUBLE DANDA}",
        "\N{ARABIC FULL STOP}",  # Urdu, Sindhi, Kashmiri
        "\N{OL CHIKI PUNCTUATION MUCAAD}",  # Santali
        "\N{MEETEI MAYEK CHEIKHEI}",  # Manipuri
    }
)


@dataclass(frozen=True, slots=True)
class PieceText:
    text: str
    pause_after: timedelta | None
    """How long the speaker paused where this piece was cut from the next; None for the last."""


def joined(pieces: Sequence[PieceText], sentence_pause: timedelta) -> str:
    """The pieces' text as one Utterance, a full stop kept only at a sentence's pause.

    A bare Agent name Saaras adds on a quiet tail is no one's words (`agent_name`), so it is left
    out, unless the Utterance opens with it. The last words kept close the Utterance, which
    ended at a turn's pause, so their full stop stays even when a cut followed them (into a quiet
    tail that came back empty)."""
    kept: list[PieceText] = []
    for i, piece in enumerate(pieces):
        text = without_phantom_name(piece.text.strip())
        if text and (i == 0 or not bare_name(text)):
            kept.append(PieceText(text, piece.pause_after))
    texts = [
        _without_closing_full_stop(p.text) if _cut_mid_sentence(p, sentence_pause) else p.text
        for p in kept[:-1]
    ]
    return " ".join([*texts, *(p.text for p in kept[-1:])])


def _cut_mid_sentence(piece: PieceText, sentence_pause: timedelta) -> bool:
    return piece.pause_after is not None and piece.pause_after < sentence_pause


def _without_closing_full_stop(text: str) -> str:
    """`text` without one closing full stop; an ellipsis ("...") is the speaker trailing off."""
    if text[-1] in FULL_STOPS and not text.endswith(".."):
        return text[:-1].rstrip()
    return text
