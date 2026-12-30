"""Speech whose language Saaras couldn't tell, heard again in the language it was in.

Asked to detect the language, Saaras gives its confidence. When it can't tell (a short question,
the first words in another language), it gives none and falls back on English: Gujarati comes out
as "CoCall to Gujaratima vaat kari shake che.", tagged `en-IN`, with words misheard and commas
missing, so the Wake Phrase is missed and the Transcript is wrong. The words it wrote are enough
to tell the language, though; told that, Saaras transcribes the same audio properly.

It costs a second or so and that piece's audio once more, only for such pieces.
"""

import asyncio
import logging
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace

from app.speech.recognition import Final, Recognition, RecognitionError

log = logging.getLogger(__name__)

type LanguageOf = Callable[[str], Awaitable[str | None]]
"""The language tag of a text, romanised or not; None if it can't be told. Raises
RecognitionError."""

_MIN_WORDS = 3
"""Fewer ("Okay.", "Haan ji.") say too little to tell a language from, and are mostly
backchannels, which can't wait."""
_TIMEOUT_S = 3.0
"""The longest a piece's text is held back; past it, it stands as first heard."""


class Rehearing:
    def __init__(
        self, recognition: Recognition, language_of: LanguageOf, timeout_s: float = _TIMEOUT_S
    ) -> None:
        self._recognition = recognition
        self._language_of = language_of
        self._timeout_s = timeout_s

    def doubts(self, final: Final) -> bool:
        """Whether Saaras only guessed that `final` is English."""
        return final.guessed and len(final.text.split()) >= _MIN_WORDS and _in_latin(final.text)

    async def settled(self, final: Final, pcm: bytes, keyterms: Sequence[str]) -> Final:
        """`final` as it should have been heard from `pcm`: itself if it is English after all or
        can't be heard again. Never raises."""
        settled = final
        try:
            async with asyncio.timeout(self._timeout_s):
                # Romanised Hindi is recognised without asking (`transcript.romanised`).
                language = (
                    await self._language_of(final.text) if _english(final.language) else None
                ) or final.language
                if language is None or _english(language):
                    return final
                settled = replace(final, language=language)
                text = await self._recognition.hear(pcm, language, keyterms)
        except (RecognitionError, TimeoutError) as error:
            log.warning("Couldn't hear speech again in its own language: %r", error)
            return settled
        except Exception:
            log.exception("Hearing speech again in its own language failed")
            return settled
        if not text.strip():
            return settled
        log.info("Heard speech taken for English again as %s", language)
        return replace(settled, text=text)


def _english(language: str | None) -> bool:
    return language is None or language.lower().startswith("en")


def _in_latin(text: str) -> bool:
    return all(unicodedata.name(c, "").startswith("LATIN") for c in text if c.isalpha())
