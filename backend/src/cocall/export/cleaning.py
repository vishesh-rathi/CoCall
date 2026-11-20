"""Turns a stored Transcript into a Clean Export with the model; the Transcript is untouched."""

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, cast

from cocall.export.figures import same_numbers
from cocall.export.model import CleanExport, CleanTurn
from cocall.export.turns import SpokenTurn, spoken_turns
from cocall.llm import Model, ModelError, TruncatedOutputError
from cocall.transcript.model import Transcript

logger = logging.getLogger(__name__)

# A request's answer repeats its input, cleaned, plus a translation if asked; Devanagari can
# take about a token per character. These bounds keep a whole answer within the output limit,
# and a cut-off answer is retried in halves.
_MAX_TURN_CHARS = 2_000
_MAX_REQUEST_CHARS = 6_000
_MAX_OUTPUT_TOKENS = 16_000
_CONCURRENT_REQUESTS = 4
_CODE_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)

_CLEAN = """\
You clean meeting transcripts for reading. You get a JSON array of speaker turns, each \
{"index": n, "text": "..."}. For each turn, remove fillers (um, uh, matlab, you know, \
haan haan...), false starts and accidental repetitions. Keep the speaker's own words and \
the language they spoke: Hinglish stays Hinglish, in the same script. Do not summarise, \
reorder, add or correct anything. Every number, amount, date, name and figure must appear \
exactly as given, written in digits as given."""

_ANSWER_CLEANED = """
Answer with only a JSON array with one {"index": n, "text": "..."} per turn."""

_ANSWER_TRANSLATED = """
Also give an English translation of each cleaned turn, keeping every number in digits.
Answer with only a JSON array with one {"index": n, "text": "...", "translation": "..."} \
per turn."""


class UnusableCleaningError(ModelError):
    """The model's answer was not the JSON the Clean Export asked for."""


@dataclass(frozen=True, slots=True)
class _Cleaned:
    text: str
    translation: str | None


async def clean_export(
    transcript: Transcript, model: Model, *, include_translation: bool
) -> CleanExport:
    turns = spoken_turns(transcript, _MAX_TURN_CHARS)
    if not turns:
        return CleanExport(transcript.meeting_id, started_at=None, turns=())
    cleaned = await _clean(model, turns, include_translation)
    started_at = turns[0].started_at
    return CleanExport(
        meeting_id=transcript.meeting_id,
        started_at=started_at,
        turns=tuple(
            CleanTurn(turn.speaker.name, turn.started_at - started_at, out.text, out.translation)
            for turn, out in zip(turns, cleaned, strict=True)
        ),
    )


async def _clean(
    model: Model, turns: list[SpokenTurn], include_translation: bool
) -> list[_Cleaned]:
    limit = asyncio.Semaphore(_CONCURRENT_REQUESTS)

    async def clean_batch(batch: list[SpokenTurn]) -> list[_Cleaned]:
        async with limit:
            return await _clean_batch(model, batch, include_translation)

    try:
        async with asyncio.TaskGroup() as requests:
            cleaning = [requests.create_task(clean_batch(batch)) for batch in _batches(turns)]
    except ExceptionGroup as failed:
        # The first failure is the export's failure; the rest were cancelled because of it.
        raise failed.exceptions[0] from None
    return [turn for batch in cleaning for turn in batch.result()]


def _batches(turns: list[SpokenTurn]) -> list[list[SpokenTurn]]:
    """Consecutive turns, as many per request as fit `_MAX_REQUEST_CHARS`."""
    batches: list[list[SpokenTurn]] = [[]]
    size = 0
    for turn in turns:
        if batches[-1] and size + len(turn.text) > _MAX_REQUEST_CHARS:
            batches.append([])
            size = 0
        batches[-1].append(turn)
        size += len(turn.text)
    return batches


async def _clean_batch(
    model: Model, turns: list[SpokenTurn], include_translation: bool
) -> list[_Cleaned]:
    """Clean the turns in one request, halving the batch while the answer gets cut off."""
    try:
        return await _request(model, turns, include_translation)
    except TruncatedOutputError:
        if len(turns) == 1:
            raise
    middle = len(turns) // 2
    return [
        *await _clean_batch(model, turns[:middle], include_translation),
        *await _clean_batch(model, turns[middle:], include_translation),
    ]


async def _request(
    model: Model, turns: list[SpokenTurn], include_translation: bool
) -> list[_Cleaned]:
    payload = [{"index": index, "text": turn.text} for index, turn in enumerate(turns)]
    answer = await model.complete(
        system=_CLEAN + (_ANSWER_TRANSLATED if include_translation else _ANSWER_CLEANED),
        prompt="Turns:\n" + json.dumps(payload, ensure_ascii=False),
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )
    by_index = {item.get("index"): item for item in _parse(answer)}
    return [_checked(turn, by_index.get(index)) for index, turn in enumerate(turns)]


def _checked(turn: SpokenTurn, answer: dict[str, Any] | None) -> _Cleaned:
    """The model's turn, falling back to the turn as spoken wherever its numbers changed."""
    if answer is None:
        logger.warning("Model skipped a turn by %s; keeping it as spoken", turn.speaker.name)
        return _Cleaned(turn.text, None)
    text = _text_field(answer, "text")
    translation = _text_field(answer, "translation")
    if text is None or not same_numbers(turn.text, text):
        logger.warning(
            "Model changed the numbers in a turn by %s; keeping it as spoken", turn.speaker.name
        )
        text = turn.text
    if translation is not None and not same_numbers(turn.text, translation):
        logger.warning(
            "Model changed the numbers in the translation of a turn by %s; leaving it out",
            turn.speaker.name,
        )
        translation = None
    return _Cleaned(text, translation)


def _text_field(answer: dict[str, Any], name: str) -> str | None:
    value = answer.get(name)
    return value if isinstance(value, str) else None


def _parse(answer: str) -> list[dict[str, Any]]:
    try:
        items = json.loads(_without_code_fence(answer))
    except json.JSONDecodeError as error:
        raise UnusableCleaningError(f"Not JSON: {answer[:200]!r}") from error
    if not isinstance(items, list):
        raise UnusableCleaningError(f"Not a JSON array: {answer[:200]!r}")
    return [item for item in cast(list[Any], items) if isinstance(item, dict)]


def _without_code_fence(answer: str) -> str:
    match = _CODE_FENCE.fullmatch(answer.strip())
    return match.group(1) if match else answer
