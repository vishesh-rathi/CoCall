"""Whether a rewritten text states the numbers of the original, in any script's digits.

A date is one value however it is written ("20.11.2026", "20 November 2026", "२० नवंबर
२०२६", "20-Nov-2026"), so writing it in the standard form changes nothing.
"""

import re
from datetime import date

from app.core.dates import dates_in as dates_in
from app.core.dates import days_in as days_in
from app.core.dates import without_dates as without_dates
from app.core.figures import amounts, figures, in_digits

_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|[\u0900-\u0903\u093a-\u094f])*")
_SMALL_NUMBERS = {
    word: str(number)
    for number, words in enumerate(
        [
            "first एक पहला पहली पहले", "second दो दूसरा दूसरी दूसरे", "third तीन तीसरा तीसरी तीसरे",
            "fourth चार चौथा चौथी", "fifth पांच पाँच", "छह छः छे", "सात", "आठ", "नौ", "दस",
        ],
        start=1,
    )
    for word in words.split()
}  # fmt: skip


def same_numbers(original: str, rewritten: str) -> bool:
    """The same numbers at the same scale: "40 lakh" isn't "40", but "40 हज़ार" is "40,000", and a
    number may be in words on one side ("दो लोग", "2 people"). Sets, not counts: dropping a
    repeated false start ("20, 20 lakh") is fine."""
    if _numbers(original) == _numbers(rewritten) and _scales(original) == _scales(rewritten):
        return True
    before, after = _values(original), _values(rewritten)
    return before - after <= _in_words(rewritten) and after - before <= _in_words(original)


def keeps_numbers(original: str, rewritten: str) -> bool:
    """Every number of `original`, scale word and percentage is in `rewritten`, which may state
    more: a number said in words ("चालीस") and written in digits. Those can't be checked
    against the original."""
    return (
        _numbers(original) <= _numbers(rewritten)
        and _scales(original) <= _scales(rewritten)
        and (_has_percentage(rewritten) or not _has_percentage(original))
    )


def _numbers(text: str) -> frozenset[str | date]:
    dates = {value for _, value in dates_in(text)}
    return frozenset(dates | figures(without_dates(text)))


def _values(text: str) -> frozenset[str | date]:
    dates = {value for _, value in dates_in(text)}
    return frozenset(dates | {amount.value for amount in amounts(without_dates(text))})


def _in_words(text: str) -> frozenset[str]:
    """The numbers `text` may state in words: English ones, and Hindi's up to ten."""
    words = (word.casefold() for word in _WORD.findall(text))
    small = {_SMALL_NUMBERS[word] for word in words if word in _SMALL_NUMBERS}
    return frozenset(small | {amount.value for amount in amounts(in_digits(text))})


def _scales(text: str) -> set[int]:
    return {amount.scale for amount in amounts(without_dates(text)) if amount.scale}


def _has_percentage(text: str) -> bool:
    """Whether any number is a percentage: a range ("10% to 15%") may be written "10-15%"."""
    return any(amount.percent for amount in amounts(without_dates(text)))
