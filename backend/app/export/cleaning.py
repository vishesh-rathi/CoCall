"""Makes a stored Transcript readable with the model; the Transcript itself is untouched."""

import asyncio
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.export.meaning import keeps_meaning
from app.export.model import ExportEntry, ExportOptions, MeetingDetails, TranscriptExport
from app.export.numbers import keeps_numbers, same_numbers
from app.llm import Model, ModelError, untrusted
from app.transcript.model import Transcript

log = logging.getLogger(__name__)

# An answer repeats its input, cleaned, plus a translation if asked; Indic scripts can take
# about a token per character. This bound keeps an answer well within the output limit.
_MAX_REQUEST_CHARS = 3_000
"""Small enough that an answer, translation included, comes within the model's timeout."""
_MAX_OUTPUT_TOKENS = 16_000
_CONCURRENT_REQUESTS = 6
_FAILURES_TO_STOP = 4
"""Requests failed in a row, each a second try, that mean the model is down: asking for
the rest would keep the Owner waiting for the same answer."""

_INSTRUCTIONS = """\
You make meeting transcripts readable. You get a JSON array of consecutive Utterances, each \
{"index": n, "speaker": "...", "texts": ["...", ...]}, where every text is the same Utterance \
written in a different script. In each text, remove fillers (um, uh, matlab, you know, haan \
haan...), false starts and accidental repetitions, cleaning every text of an Utterance the \
same way. Keep the speaker's own words and the language they spoke. Keep every word in the \
script it is written in: an English word written in Devanagari or Gujarati stays in that \
script, never in Latin letters. Do not summarise, reorder, add or correct anything. Every \
name must appear exactly as given. Write every number, amount, date and time in its standard \
form, in 0-9 digits, in every text: a number said in words becomes digits ("चालीस" is "40", \
"साढ़े तीन बजे" is "3:30"); amounts of money take their currency's sign, replacing a word \
such as "rupees", and that currency's digit grouping, Indian for rupees ("₹96,000", "₹40 lakh", \
"₹40 लाख", "$150,000"); percentages \
are written "10%", dates "05-Dec-2026", and times "3:30 PM" where the Utterance says whether \
it is AM or PM. A number already in digits keeps its value and its unit: never change, round \
or convert it (40 lakh stays 40 lakh, never 4,000,000). Return one entry per Utterance, with \
its index and its cleaned texts in the order given."""
_NO_TRANSLATION = "\nSet every translation to null."
_WITH_TRANSLATION = """
Also give an English translation of each cleaned Utterance, writing every number, amount, date \
and time exactly as its cleaned texts do."""


class _Cleaned(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    texts: list[str]
    translation: str | None


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[_Cleaned]


async def prepare_export(
    transcript: Transcript,
    details: MeetingDetails,
    options: ExportOptions,
    model: Model,
    *,
    exported_at: datetime,
) -> TranscriptExport:
    spoken = [
        ExportEntry(
            u.participant.key,
            u.participant.name,
            u.started_at,
            {s: u.text_in(s) for s in options.scripts},
        )
        for u in transcript.utterances
    ]
    entries = await _cleaned(model, spoken, options.include_translation)
    languages = {u.language: None for u in transcript.utterances if u.language is not None}
    return TranscriptExport(details, options, exported_at, tuple(entries), tuple(languages))


async def _cleaned(model: Model, spoken: list[ExportEntry], translate: bool) -> list[ExportEntry]:
    """Each entry made readable. One whose request failed twice stays as spoken, marked
    `uncleaned`; raises ModelError only when the model made none of them readable."""
    cleaning = _Cleaning(model, translate)
    limit = asyncio.Semaphore(_CONCURRENT_REQUESTS)

    async def clean(batch: list[ExportEntry]) -> list[ExportEntry]:
        async with limit:
            return await cleaning.clean(batch)

    try:
        async with asyncio.TaskGroup() as requests:
            batches = [requests.create_task(clean(batch)) for batch in _batches(spoken)]
    except ExceptionGroup as failed:
        # The first failure is the export's failure; the rest were cancelled because of it.
        raise failed.exceptions[0] from None
    entries = [entry for batch in batches for entry in batch.result()]
    if cleaning.failure is not None and all(entry.uncleaned for entry in entries):
        raise cleaning.failure
    return entries


@dataclass
class _Cleaning:
    """One export's requests, and how they are going."""

    model: Model
    translate: bool
    failure: ModelError | None = None
    """The last request's to fail for good."""
    any_cleaned: bool = False
    _failed_in_a_row: int = 0

    async def clean(self, batch: list[ExportEntry]) -> list[ExportEntry]:
        """The batch cleaned; on failure once more in halves, as too long an answer is the
        failure a smaller request cures."""
        if self._failed_in_a_row >= _FAILURES_TO_STOP:
            return _as_spoken(batch)
        try:
            return self._succeeded(await _request(self.model, batch, self.translate))
        except ModelError as error:
            log.warning("Couldn't clean %d Utterances; trying again: %s", len(batch), error)
        half = (len(batch) + 1) // 2
        return [
            entry
            for part in (batch[:half], batch[half:])
            if part
            for entry in await self._last_try(part)
        ]

    async def _last_try(self, batch: list[ExportEntry]) -> list[ExportEntry]:
        try:
            return self._succeeded(await _request(self.model, batch, self.translate))
        except ModelError as error:
            log.warning("Couldn't clean %d Utterances; keeping them as spoken", len(batch))
            self.failure = error
            self._failed_in_a_row += 1
            if self._failed_in_a_row >= _FAILURES_TO_STOP and not self.any_cleaned:
                raise
            return _as_spoken(batch)

    def _succeeded(self, entries: list[ExportEntry]) -> list[ExportEntry]:
        self.any_cleaned, self._failed_in_a_row = True, 0
        return entries


def _as_spoken(batch: list[ExportEntry]) -> list[ExportEntry]:
    return [replace(entry, uncleaned=True) for entry in batch]


def _batches(spoken: list[ExportEntry]) -> Iterator[list[ExportEntry]]:
    """Consecutive Utterances, as many per request as fit `_MAX_REQUEST_CHARS`."""
    batch: list[ExportEntry] = []
    size = 0
    for utterance in spoken:
        length = sum(len(text) for text in utterance.texts.values())
        if batch and size + length > _MAX_REQUEST_CHARS:
            yield batch
            batch, size = [], 0
        batch.append(utterance)
        size += length
    if batch:
        yield batch


async def _request(model: Model, batch: list[ExportEntry], translate: bool) -> list[ExportEntry]:
    payload = [
        {"index": i, "speaker": s.speaker, "texts": [untrusted(t) for t in s.texts.values()]}
        for i, s in enumerate(batch)
    ]
    answer = await model.answer(
        task="clean-transcript",
        system=_INSTRUCTIONS + (_WITH_TRANSLATION if translate else _NO_TRANSLATION),
        prompt="Utterances:\n" + json.dumps(payload, ensure_ascii=False),
        schema=_Answer,
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )
    by_index = {cleaned.index: cleaned for cleaned in answer.entries}
    return [_checked(spoken, by_index.get(i), translate) for i, spoken in enumerate(batch)]


def _checked(spoken: ExportEntry, answer: _Cleaned | None, translate: bool) -> ExportEntry:
    """The model's entry, falling back to the words as spoken wherever it changed more than it
    may. A translation must state the numbers of the cleaned text it translates."""
    if answer is None or len(answer.texts) != len(spoken.texts):
        log.warning("Model skipped an Utterance; keeping it as spoken")
        return spoken
    texts = {
        script: _kept(said, cleaned)
        for (script, said), cleaned in zip(spoken.texts.items(), answer.texts, strict=True)
    }
    first = next(iter(texts.values()))
    translation = (answer.translation or "").strip() if translate else ""
    if translation and not same_numbers(first, translation):
        log.warning("Model changed the numbers translating an Utterance; leaving it out")
        translation = ""
    return replace(spoken, texts=texts, translation=translation or None)


def _kept(said: str, cleaned: str) -> str:
    """The cleaned text, unless the model emptied it, changed or dropped a number, or did more
    than remove words (`keeps_meaning`)."""
    cleaned = cleaned.strip()
    if not cleaned or not keeps_numbers(said, cleaned):
        log.warning("Model changed the numbers in an Utterance; keeping it as spoken")
        return said
    if not keeps_meaning(said, cleaned):
        log.warning("Model rewrote the words of an Utterance; keeping it as spoken")
        return said
    return cleaned
