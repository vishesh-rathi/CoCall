"""The currencies CoCall reads and writes. This table is the one place they are named: how an
amount is recognised in text, told from another currency's and shown in a workbook all follow
from it, so supporting another currency is adding its row."""

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Currency:
    symbol: str
    """How an amount in it is shown; read before or after a number."""
    also: str = ""
    """Other signs written only before a number: "Rs. 500"."""
    codes: str = ""
    """Words written before or after a number: "INR 500", "500 INR"."""
    words: str = ""
    """Words and marks written only after a number: "500 rupees"."""
    in_lakhs: bool = False
    """Digits grouped as 1,00,00,000 rather than 10,000,000."""


# A word that means something else beside a number is left out: "5 pounds", "2 CAD drawings",
# "try 3", and "sar", which a Hindi speaker says after a phone number.
CURRENCIES = (
    Currency("₹", "rs.", "inr rs", "rupee rupees /- रुपये रुपए रुपयों", in_lakhs=True),
    Currency("$", "us$", "usd", "dollar dollars"),
    Currency("€", codes="eur", words="euro euros"),
    Currency("£", codes="gbp"),
    Currency("¥", "jp¥", "jpy", "yen"),
    Currency("CN¥", codes="cny rmb", words="yuan"),
    Currency("A$", "au$", "aud"),
    Currency("C$", "ca$"),
    Currency("S$", "sg$", "sgd"),
    Currency("HK$", codes="hkd"),
    Currency("NZ$", codes="nzd"),
    Currency("AED", "dhs", words="dirham dirhams"),
    Currency("CHF"),
    Currency("৳", codes="bdt", words="taka", in_lakhs=True),
)

_BY_SPELLING = {
    spelling: currency
    for currency in CURRENCIES
    for spelling in (
        f"{currency.symbol} {currency.also} {currency.codes} {currency.words}".casefold().split()
    )
}


def currency_of(written: str) -> Currency:
    """The currency a match of `CURRENCY` or `MONEY_WORD` names."""
    return _BY_SPELLING[written.casefold()]


def _any_of(spellings: Iterable[str]) -> str:
    return "|".join(sorted(map(re.escape, spellings), key=len, reverse=True))


def _spellings(*fields: str) -> set[str]:
    return {word for c in CURRENCIES for field in fields for word in getattr(c, field).split()}


_BEFORE = _spellings("symbol", "also", "codes")
_AFTER = _spellings("symbol", "codes", "words")
_LATIN_AFTER = {word for word in _AFTER if word[0].isascii() and word[0].isalpha()}

_LATIN_BEFORE = {spelling for spelling in _BEFORE if spelling[0].isalpha()}
_INITIALS = "".join(sorted({spelling[0].casefold() for spelling in _LATIN_BEFORE}))

CURRENCY = (
    rf"(?:{_any_of(_BEFORE - _LATIN_BEFORE)}"
    rf"|(?=[{_INITIALS}])(?<![a-z])(?:{_any_of(_LATIN_BEFORE)}))"
)
"""A currency before a number: never the end of a word ("offers 3"). The lookahead only saves time:
this is tried at every character of a Transcript."""
MONEY_WORD = rf"(?:(?:{_any_of(_LATIN_AFTER)})(?!\w)|{_any_of(_AFTER - _LATIN_AFTER)})(?!\s*\d)"
"""A currency after a number: "500 INR", "500/-"."""
