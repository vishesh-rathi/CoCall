"""Dates, days and times of day in text, each read one way however it is written ("20.11.2026",
"20 November 2026", "२० नवंबर २०२६"), for whoever compares them: the export's number guard,
Artifacts' Unsupported Figures and the meeting answers' guardrails."""

import re
from collections.abc import Callable
from datetime import date

from app.core.figures import in_digits

type Day = tuple[int, int]
"""A day of a year not named: (month, day)."""
type Clock = tuple[int, int]
"""An hour of 12, from 0, and a minute: 3:30 AM, 3:30 PM and "half past three" are (3, 30)."""

_MONTHS = {
    name: number
    for number, names in enumerate(
        [
            ("january", "jan", "जनवरी"),
            ("february", "feb", "फरवरी", "फ़रवरी"),
            ("march", "mar", "मार्च"),
            ("april", "apr", "अप्रैल", "अप्रेल"),
            ("may", "मई"),
            ("june", "jun", "जून"),
            ("july", "jul", "जुलाई"),
            ("august", "aug", "अगस्त"),
            ("september", "sep", "sept", "सितंबर", "सितम्बर"),
            ("october", "oct", "अक्टूबर", "अक्तूबर"),
            ("november", "nov", "नवंबर", "नवम्बर"),
            ("december", "dec", "दिसंबर", "दिसम्बर"),
        ],
        start=1,
    )
    for name in names
}
_MONTH = "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))
_ORDINAL = r"(?:st|nd|rd|th)?"
_DAY = rf"(\d{{1,2}}){_ORDINAL}"
_DATE = re.compile(
    rf"(?<!\d)(?<!\d[.,])(?:"
    rf"(?P<day>\d{{1,2}}){_ORDINAL}"
    rf"(?:[./-](?P<number>\d{{1,2}})[./-]|(?:\s+of)?[\s-]+(?P<name>{_MONTH})\.?[\s,-]+)"
    rf"(?P<year>\d{{4}})"
    rf"|(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})"
    rf"|(?<![a-z])(?P<month>{_MONTH})\.?\s+(?P<after>\d{{1,2}}){_ORDINAL},?\s+(?P<last>\d{{4}})"
    rf")(?![.,]?\d)",
    re.IGNORECASE,
)
_NO_YEAR = r"(?![\s,.-]*\d{4})"
_YEARLESS = re.compile(
    rf"(?<![\d.,/-]){_DAY}(?:\s+of)?[\s-]+({_MONTH})(?![a-z])\.?{_NO_YEAR}"
    rf"|(?<![a-z])({_MONTH})\.?\s+{_DAY}(?![\d.,/-]){_NO_YEAR}",
    re.IGNORECASE,
)
"""A day of a month with no year: "12 December", "12th of Dec", "December 12"."""

_DAY_ALONE = re.compile(
    r"(?<![\d.,:/-])(\d{1,2})(?:(?:st|nd|rd|th)\b|\s*(?:तारीख|taar?ee?kh?|tarikh)(?![^\W\d_]))",
    re.IGNORECASE,
)
"""A day of a month not named: "by the 20th", "20 तारीख"."""

_HOURS = {
    word: hour
    for hour, words in enumerate(
        [
            "ek एक", "do दो", "teen तीन", "char chaar चार", "paanch panch पांच पाँच",
            "chhe che छह छः छे", "saat सात", "aath आठ", "nau नौ", "das दस",
            "gyarah ग्यारह", "barah बारह",
        ],
        start=1,
    )
    for word in words.split()
}  # fmt: skip
_HOUR = rf"(?:\d{{1,2}}|{'|'.join(sorted(map(re.escape, _HOURS), key=len, reverse=True))})"
_OCLOCK = r"(?:[ap]\.?m\b\.?|o['\u2019]?clock|baje|बजे)"
CLOCK = (
    rf"(?<![\d.,:])\d{{1,2}}"
    rf"(?::\d{{2}}(?::\d{{2}})?(?!\d)(?:\s*{_OCLOCK})?|(?:\.\d{{2}})?\s*{_OCLOCK})"
)
"""A time of day in digits: "3:30", "3:30 PM", "3.30 pm", "3 बजे"."""
_CLOCK = re.compile(CLOCK, re.IGNORECASE)
_CLOCK_DIGITS = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?")
_PAST = {
    **dict.fromkeys(("half past", "sadhe", "saadhe", "साढ़े", "साढे"), 30),
    **dict.fromkeys(("quarter past", "sava", "sawa", "सवा"), 15),
    **dict.fromkeys(("quarter to", "paune", "pone", "पौने"), -15),
}
_SAID_CLOCK = re.compile(
    rf"(?<![^\W_])({'|'.join(sorted(map(re.escape, _PAST), key=len, reverse=True))})\s+({_HOUR})"
    rf"(?![^\W_])|(?<![^\W_])({_HOUR})\s+(?:baje|बजे)(?![^\W_])",
    re.IGNORECASE,
)
"""A time said in words: "half past three", "साढ़े तीन बजे", "teen baje"."""


def dates_in(text: str) -> list[tuple[str, date | str]]:
    """Each date in `text`, as written and as one value (a non-date such as 31.02.2026 is its
    own written form)."""
    return [(match.group(), _value(match)) for match in _DATE.finditer(text)]


def without_dates(text: str) -> str:
    return _DATE.sub(" ", text)


def days_in(text: str) -> list[Day]:
    """Each day of a month `text` names without its year, as (month, day): "on 12 December"
    is (12, 12). Not checked as a calendar date, which takes a year."""
    return [_day(match) for match in _YEARLESS.finditer(without_dates(text))]


def lone_days_in(text: str) -> set[int]:
    """Each day of the month `text` names without the month: "by the 20th", "20 तारीख"."""
    return {int(match[1]) for match in _DAY_ALONE.finditer(_YEARLESS.sub(" ", text))}


def times_in(text: str) -> set[Clock]:
    """Each time of day in `text`, in digits or said in words."""
    text = in_digits(text)
    found = {clock_of(match[0]) for match in _CLOCK.finditer(text)}
    for match in _SAID_CLOCK.finditer(text):
        minutes = _PAST[match[1].casefold()] if match[1] else 0
        hour = match[2] or match[3]
        hours = _HOURS.get(hour.casefold()) or int(hour)
        found.add(((hours - (minutes < 0)) % 12, minutes % 60))
    return found


def dropping(
    text: str,
    *,
    dates: Callable[[date | str], bool],
    days: Callable[[Day], bool],
    times: Callable[[Clock], bool],
) -> str:
    """`text` without each date, day and time of day for which the test says so."""
    text = _DATE.sub(lambda match: " " if dates(_value(match)) else match[0], text)
    text = _YEARLESS.sub(lambda match: " " if days(_day(match)) else match[0], text)
    return _CLOCK.sub(lambda match: " " if times(clock_of(match[0])) else match[0], text)


def clock_of(written: str) -> Clock:
    """The time a match of `CLOCK` says."""
    match = _CLOCK_DIGITS.match(written)
    assert match is not None, "a CLOCK starts with digits"
    return int(match[1]) % 12, int(match[2] or 0)


def _day(match: re.Match[str]) -> Day:
    day, month, month_first, day_after = match.groups()
    return _MONTHS[(month or month_first).casefold()], int(day or day_after)


def _value(match: re.Match[str]) -> date | str:
    try:
        if match["iso"]:
            year, month, day = map(int, match["iso"].split("-"))
            return date(year, month, day)
        if match["month"]:
            return date(int(match["last"]), _MONTHS[match["month"].casefold()], int(match["after"]))
        month = int(match["number"]) if match["number"] else _MONTHS[match["name"].casefold()]
        return date(int(match["year"]), month, int(match["day"]))
    except ValueError:
        return match.group()  # Not a calendar date (31.02.2026): compared as written.
