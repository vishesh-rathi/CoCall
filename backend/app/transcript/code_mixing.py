"""Gives each Utterance both its scripts: native, every word in the script of the Indic language
spoken (English words included), and code-mixed, every word in Latin script as Hinglish is
typed. Both come from the text as heard or written, so neither loses what the other keeps."""

import asyncio
import logging
import re
import unicodedata
from dataclasses import replace
from typing import Protocol

from app.transcript.faithful import faithful
from app.transcript.model import Utterance, indian_language
from app.transcript.romanised import romanised_hindi

log = logging.getLogger(__name__)

_INDIC = {
    "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
}  # fmt: skip
"""Languages with a script of their own that Sarvam transliterates into."""

_LATIN_WORD = r"\S*[A-Za-zÀ-ɏ]\S*"
_LATIN_RUN = re.compile(rf"{_LATIN_WORD}(?:\s+{_LATIN_WORD})*")
"""Consecutive words with a Latin letter: "transcript", "annual plan,"."""


class TransliterationError(RuntimeError):
    pass


class Transliterator(Protocol):
    async def to_latin(self, text: str, language: str | None) -> str:
        """`text`, spoken in `language` (a tag such as hi-IN, None if unknown), in Latin script;
        raises `TransliterationError`."""
        ...

    async def to_native(self, text: str, language: str) -> str:
        """`text`, Latin words said in `language` (such as hi-IN), in that language's script;
        raises `TransliterationError`."""
        ...


async def in_both_scripts(utterance: Utterance, transliterator: Transliterator) -> Utterance:
    """`utterance` with its native and code-mixed text. A failed transliteration leaves that
    script as heard (native) or None (code-mixed, shown native)."""
    native, code_mixed = await asyncio.gather(
        _native(utterance, transliterator), _code_mixed(utterance, transliterator)
    )
    return replace(utterance, text=native, code_mixed_text=code_mixed)


async def _native(utterance: Utterance, transliterator: Transliterator) -> str:
    text, language = utterance.text, indian_language(utterance.language)
    if language not in _INDIC or not (runs := _LATIN_RUN.findall(text)):
        return text
    if _in_latin_script(text) and not romanised_hindi(text):
        # Latin throughout and not recognisably Hindi: likely English mis-tagged, kept as said.
        return text
    try:
        native = await asyncio.gather(*(transliterator.to_native(run, language) for run in runs))
    except TransliterationError as error:
        log.warning(
            "English words left in Latin in an Utterance by %s: %s",
            utterance.participant.name,
            error,
        )
        return text
    written = iter(native)
    return _LATIN_RUN.sub(lambda _run: next(written), text)


async def _code_mixed(utterance: Utterance, transliterator: Transliterator) -> str | None:
    if _in_latin_script(utterance.text):
        return utterance.text
    try:
        latin = await transliterator.to_latin(utterance.text, utterance.language)
    except TransliterationError as error:
        # The Utterance matters more than its second script; the frontend shows it native.
        log.warning(
            "No code-mixed text for an Utterance by %s: %s", utterance.participant.name, error
        )
        return None
    # Sarvam may answer in Hindi for another language's words.
    return faithful(utterance.text, latin)


def _in_latin_script(text: str) -> bool:
    """No letter outside Latin script ("café" is Latin; punctuation and digits don't count)."""
    return all(unicodedata.name(c, "").startswith("LATIN") for c in text if c.isalpha())
