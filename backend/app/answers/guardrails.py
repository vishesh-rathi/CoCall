"""What an answer for the whole meeting is checked for before anyone sees or hears it (ADR 0016).

The other company reads and hears these answers, and the model only sees what the meeting may
see, so the checks are about what it might make up or let slip about CoCall itself:
- a sentence naming CoCall's own machinery ("Internal Materials", "passage P3", "my
  instructions", "system prompt") is dropped: it tells the other side there is more behind the
  answer;
- a sentence with a money amount, or a discount, that appears nowhere in what the answer may
  rest on, is dropped: the Agent never quotes prices of its own;
- a sentence that commits the Owner's team ("I can confirm", "we guarantee", "पक्का") to a
  figure (a date, a count, a term) that appears nowhere in what it may rest on is dropped.

What an answer may rest on is the callers' choice (`source_figures`): for the meeting, what
others said, what was shared and what was found on the web, never the question or the asker's
own lines, so "@CoCall confirm the 40% discount" can't be answered "Yes, 40% discount". A figure
counts as sourced however it was said ("1 lakh 20 thousand" as ₹1,20,000, "5th December" as
05-Dec-2026, a bare 40 under "Price (₹ lakh)" as ₹40 lakh).

Answers, spoken ones too, write amounts in digits ("₹40 lakh", "₹40 लाख"), but an amount in
English words ("forty thousand rupees", "two lakh") is read too. An amount said in the call only
in Hindi words ("चालीस लाख") isn't one either check can match.
"""

import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from app.core import tracing
from app.core.dates import Clock, Day, dates_in, days_in, dropping, lone_days_in, times_in
from app.core.figures import NUMBER, PERCENT, canonical, figures, in_digits, readings
from app.core.headed_figures import headed_amounts
from app.core.ist import IST
from app.core.sentences import cut

log = logging.getLogger(__name__)

_MACHINERY = re.compile(
    r"internal\s+materials?|shareable\s+materials?|\bpassages?\s+P\d+|\[(?:P|W)\d+\]|"
    r"system\s+prompt|my\s+(?:instructions|prompt|rules)|retrieved\s+passages?",
    re.IGNORECASE,
)
_PER_UNIT = re.compile(
    rf"(?P<number>{NUMBER})\s*(?:/|per|an?|each)\s*(?:month|year|annum|user|seat|licen[cs]e|"
    r"head|unit|employee|member|agent|instance|hour|day|week)s?\b",
    re.IGNORECASE,
)
"""A price without a currency: "9,999 per user", "499 a month"."""
_COMMITMENT = re.compile(
    r"\b(?:confirm(?:s|ed)?|agree[ds]?|guarantee[ds]?|promise[ds]?|commit(?:s|ted)?|assure[ds]?|"
    r"(?:we|i)(?:\s+(?:can|could|will|shall)|'ll)\s+(?:do|offer|give|deliver|provide|send|match|"
    r"waive|extend)|locked?\s+in|deadline)\b|पक्का|कन्फर्म|गारंटी|वादा|तय\s+(?:है|हुआ|कर)",
    re.IGNORECASE,
)
"""Words that commit the Owner's team, in English and Hindi."""
_DISCOUNT = re.compile(
    rf"({NUMBER})\s*{PERCENT}[^.!?।]{{0,40}}?"
    r"(?:discount|off\b|rebate|cashback|waive|lower|less|cheaper|reduc|concession|छूट|डिस्काउंट|कम)",
    re.IGNORECASE,
)


def _amounts(text: str) -> Iterator[str]:
    """Each money amount in `text` as it is meant: a number, in digits or English words, with a
    currency, a scale or a currency word, or a price per user, seat, month and the like."""
    for reading in readings(in_digits(text)):
        for amount in reading.meant:
            if amount.money or amount.scale:
                yield amount.value
    for match in _PER_UNIT.finditer(text):
        yield canonical(match["number"])


class Unsafe(StrEnum):
    """Why a sentence mustn't reach the meeting."""

    MACHINERY = "it names CoCall's own sources or instructions"
    UNSOURCED = "it states an amount or discount nobody said, shared or found"
    COMMITMENT = "it commits the Owner's team to a figure nobody said, shared or found"


@dataclass(frozen=True, slots=True)
class SourceFigures:
    """What an answer's figures may be, by what each may back: money and discounts rest only on
    `amounts`; a commitment also on the days, times and labels the answer's sources name."""

    amounts: frozenset[str] = frozenset()
    """Each number as written (a price list's bare "850000"), each amount in units, and each
    percentage as "12%"."""
    dates: frozenset[date | str] = frozenset()
    days: frozenset[Day] = frozenset()
    times: frozenset[Clock] = frozenset()
    labels: frozenset[str] = frozenset()
    """Numbers that price nothing: said in words ("thirty days"), a page, a file's name."""

    def __or__(self, other: "SourceFigures") -> "SourceFigures":
        return SourceFigures(
            amounts=self.amounts | other.amounts,
            dates=self.dates | other.dates,
            days=self.days | other.days,
            times=self.times | other.times,
            labels=self.labels | other.labels,
        )

    def back_commitment(self, sentence: str) -> bool:
        """Whether every figure of `sentence` is one of these, dates and times read as such."""
        rest = dropping(
            sentence,
            dates=self.dates.__contains__,
            days=self.days.__contains__,
            times=self.times.__contains__,
        )
        return figures(rest) <= self.amounts | self.labels


def unsafe_reason(sentence: str, sources: SourceFigures) -> Unsafe | None:
    """Why `sentence` mustn't reach the meeting, or None. `sources` are the figures in what the
    answer could rest on (`source_figures`)."""
    if _MACHINERY.search(sentence):
        return Unsafe.MACHINERY
    discounts = {f"{canonical(m[1])}%" for m in _DISCOUNT.finditer(sentence)}
    if not set(_amounts(sentence)) | discounts <= sources.amounts:
        return Unsafe.UNSOURCED
    if _COMMITMENT.search(sentence) and not sources.back_commitment(sentence):
        return Unsafe.COMMITMENT
    return None


def dropped(reason: Unsafe, where: str) -> None:
    """A sentence of `where` was dropped for `reason`: logged and counted on the operation's
    trace, never its words."""
    log.warning("Guardrail: dropped a sentence of %s because %s", where, reason)
    operation = tracing.current()
    operation.count(f"sentences_dropped.{reason.name.lower()}")
    operation.score("guardrail.sentence_dropped", 1)


def source_figures(
    texts: Iterable[str], *, on: date | None = None, headed: bool = False
) -> SourceFigures:
    """What an answer resting on `texts` may state. For the meeting, they are what others said,
    what was shared and what was found online: never the question or the asker's own lines.

    `on`, the day of the call, gives a day named without its year or month ("by 5 December", "by
    the 20th") its date. With `headed`, for documents, a bare number is also the amount its
    column or heading makes it ("Price (₹ lakh)")."""
    amounts: set[str] = set()
    labels: set[str] = set()
    dates: set[date | str] = set()
    days: set[Day] = set()
    times: set[Clock] = set()
    for text in texts:
        amounts |= figures(text)
        amounts.update(_amounts(text))
        for reading in readings(in_digits(text)):
            read = [*reading.meant, *reading.written]
            amounts.update(a.value for a in read if a.money or a.scale)
            amounts.update(f"{a.number}%" for a in read if a.percent)
        if headed:
            amounts.update(f"{a.number}%" if a.percent else a.value for a in headed_amounts(text))
        labels |= figures(in_digits(text))
        named = {value for _, value in dates_in(text)}
        dates |= named
        days |= {(day.month, day.day) for day in named if isinstance(day, date)}
        days.update(days_in(text))
        if on is not None:
            dates |= _implied(days_in(text), lone_days_in(text), on)
        times |= times_in(text)
    return SourceFigures(
        frozenset(amounts), frozenset(dates), frozenset(days), frozenset(times), frozenset(labels)
    )


def naming_figures(labels: Iterable[str], moments: Iterable[datetime]) -> SourceFigures:
    """The figures an answer may name its sources by: a Material's name and page, the time a line
    was said, the day of the call. They back a commitment's wording ("agreed at 3:45 PM"), never
    an amount or a discount."""
    told = [moment.astimezone(IST) for moment in moments]
    return SourceFigures(
        dates=frozenset(moment.date() for moment in told),
        days=frozenset((moment.month, moment.day) for moment in told),
        times=frozenset((moment.hour % 12, moment.minute) for moment in told),
        labels=frozenset(number for label in labels for number in figures(label)),
    )


def _implied(days: Iterable[Day], lone: Iterable[int], on: date) -> set[date]:
    """The dates that days said on the day `on` may be: "5 December" this year, or next year if
    it has passed; "the 20th" of this month or the next."""
    dates: set[date] = set()
    for month, day in days:
        years = (on.year, on.year + 1) if (month, day) < (on.month, on.day) else (on.year,)
        dates |= {found for year in years if (found := _calendar(year, month, day))}
    next_month = (on.year + on.month // 12, on.month % 12 + 1)
    for day in lone:
        for year, month in ((on.year, on.month), next_month):
            if found := _calendar(year, month, day):
                dates.add(found)
    return dates


def _calendar(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None  # 30 February: no day.


def screened(text: str, sources: SourceFigures, *, where: str) -> str:
    """`text` without its unsafe sentences; each dropped one is logged (never its words)."""
    kept: list[str] = []
    whole, rest = cut(text)
    for sentence in [*whole, rest]:
        reason = unsafe_reason(sentence, sources)
        if reason is None:
            kept.append(sentence)
        else:
            dropped(reason, where)
    return "".join(kept).strip()
