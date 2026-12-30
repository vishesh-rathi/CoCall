"""Numbers in text, each read one way, so a figure can be compared however it was written: the one
reading of amounts behind the answer guardrails, Unsupported Figures, the export's number guard
and the Verifier."""

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal

from app.core.currencies import CURRENCY, MONEY_WORD

NUMBER = r"\d+(?:[.,]\d+)*"
"""A number as written: `\\d` matches every script's digits (४०, ૨૦); commas group digits."""
_NUMBER = re.compile(NUMBER)

_LATIN_SCALES = {
    **dict.fromkeys(("k", "thousand", "hazar", "hazaar"), 10**3),
    **dict.fromkeys(("lakh", "lakhs", "laakh", "lac", "lacs"), 10**5),
    **dict.fromkeys(("million", "mn"), 10**6),
    **dict.fromkeys(("crore", "crores", "cr", "karod"), 10**7),
    **dict.fromkeys(("billion", "bn"), 10**9),
}
_LETTER_SCALES = {"l": 10**5, "m": 10**6, "b": 10**9}
"""Read only after a currency: "₹40L" is an amount, "5 m" a length."""
_INDIC_SCALES = {
    unicodedata.normalize("NFC", stem): scale
    for scale, stems in {
        10**3: "हज़ार हजार হাজার હજાર ஆயிர ఆయిర వేల వెయ్యి ಸಾವಿರ ആയിര ਹਜ਼ਾਰ ਹਜਾਰ ହଜାର",
        10**5: "लाख লাখ লক্ষ લાખ லட்ச లక్ష ಲಕ್ಷ ലക്ഷ ਲੱਖ ଲକ୍ଷ",
        10**7: "करोड़ करोड कोटी কোটি કરોડ கோடி కోటి కోట్ల ಕೋಟಿ കോടി ਕਰੋੜ କୋଟି",
    }.items()
    for stem in stems.split()
}
"""Stems: these languages add their endings to the word ("లక్షలు", "லட்சத்துக்கு")."""
_SCALES = _LATIN_SCALES | _LETTER_SCALES | _INDIC_SCALES

_ONE_CHARACTER = {
    "ज\u093c": "\u095b",
    "ड\u093c": "\u095c",
    "फ\u093c": "\u095e",
    "ਜ\u0a3c": "\u0a5b",
}
"""Letters with a nukta, which text also holds as one character each."""


def _any_of(words: Iterable[str]) -> str:
    """A pattern for any of `words` (NFC), the longest first, each nukta however it is encoded."""
    spelt = set(words)
    for two, one in _ONE_CHARACTER.items():
        spelt |= {word.replace(two, one) for word in spelt}
    return "|".join(sorted(map(re.escape, spelt), key=len, reverse=True))


SCALE = rf"(?:(?:{_any_of(_LATIN_SCALES)})(?!\w)|{_any_of(_INDIC_SCALES)})"
"""A scale word after a number: "lakh", "crore", "लाख"."""
_PERCENT_WORDS = "प्रतिशत परसेंट फ़ीसदी फीसदी टक्के শতাংশ ટકા சதவீத శాత ಪ್ರತಿಶತ ശതമാന ਪ੍ਰਤੀਸ਼ਤ ପ୍ରତିଶତ"
PERCENT = (
    rf"(?:%|percent\b|per\s+cent\b|"
    rf"{_any_of(unicodedata.normalize('NFC', word) for word in _PERCENT_WORDS.split())})"
)
AMOUNT = (
    rf"(?:(?P<currency>{CURRENCY})\s*)?(?P<number>{NUMBER})"
    rf"(?:\s*(?P<scale>{SCALE}|(?(currency)[{''.join(_LETTER_SCALES)}](?!\w)|(?!))))?"
    rf"(?:\s*(?P<word>{MONEY_WORD}))?"
    rf"(?:\s*(?P<percent>{PERCENT}))?"
)
"""A number with whatever says what it counts; match it ignoring case."""
_AMOUNT = re.compile(AMOUNT, re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Amount:
    """A number in text, and what it was written with."""

    written: str
    number: str
    """The digits alone, `canonical`: "40" of "₹40 lakh"."""
    value: str
    """In units and `canonical`: "₹40 lakh" and "40,00,000" are both "4000000"."""
    money: bool
    """Written with a currency."""
    scale: int | None
    """What its scale word multiplies by: 100,000 for "lakh"."""
    percent: bool

    @classmethod
    def of(cls, match: re.Match[str]) -> "Amount":
        """What a match of `AMOUNT` says."""
        return cls(
            written=match.group().strip(),
            number=canonical(match["number"]),
            value=in_units(match["number"], match["scale"]),
            money=bool(match["currency"] or match["word"]),
            scale=scale_of(match["scale"]) if match["scale"] else None,
            percent=bool(match["percent"]),
        )


def amounts(text: str) -> Iterator[Amount]:
    """Every number in `text`, in order, with what it was written with."""
    return map(Amount.of, _AMOUNT.finditer(text))


@dataclass(frozen=True, slots=True)
class Reading:
    """One amount or range as a person means it, and the numbers it was written with."""

    meant: tuple[Amount, ...]
    """ "1 crore 20 lakh" is one amount, 12000000; "40 to 50 lakh" is 40 lakh and 50 lakh."""
    written: tuple[Amount, ...]
    """Each number on its own, as `amounts` finds it."""


_SAME_AMOUNT = re.compile(r"\s+")
"""Between the parts of one amount: "1 crore 20 lakh". Not "and", which also joins two."""
_RANGE = re.compile(r"\s*[-\u2013\u2014]\s*|\s+(?:to|se|से)\s+", re.IGNORECASE)
_BETWEEN = re.compile(r"\s+(?:and|aur|और)\s+", re.IGNORECASE)
_BETWEEN_BEFORE = re.compile(r"\bbetween\s+$", re.IGNORECASE)
_LABEL_RATIO = 4
""" "Option 2 - 40 lakh" is a label and an amount: a spaced dash joins a range only when its
ends are within this many times of each other ("10 - 15 lakh")."""


def readings(text: str) -> Iterator[Reading]:
    """Every number in `text`, in order, read with its neighbours: the parts of a compound
    amount summed ("1 lakh 20 thousand"), and a range's first number given the unit written
    only after its second ("10 to 15 percent")."""
    matches = list(_AMOUNT.finditer(text))
    at = 0
    while at < len(matches):
        end = _compound_end(text, matches, at)
        first = Amount.of(matches[at])
        parts = (first, *map(Amount.of, matches[at + 1 : end]))
        if end > at + 1:
            whole = text[matches[at].start() : matches[end - 1].end()]
            yield Reading((_summed(whole, parts),), parts)
        elif end < len(matches) and _is_range(text, matches[at], matches[end]):
            second = Amount.of(matches[end])
            end += 1
            yield Reading((_with_unit_of(second, first), second), (first, second))
        else:
            yield Reading(parts, parts)
        at = end


def _compound_end(text: str, matches: list[re.Match[str]], at: int) -> int:
    """Just past the last part of the amount that starts at `matches[at]`: each part is worth
    less than one of the scale before it, and an unscaled last part names its currency
    ("1 thousand 200 rupees"; not "5 lakh 200 seats")."""
    end = at + 1
    while end < len(matches):
        before, part = matches[end - 1], matches[end]
        if not before["scale"] or not before["number"].replace(",", "").isdigit():
            break
        if before["word"] or before["percent"] or part["currency"] or part["percent"]:
            break
        if not _SAME_AMOUNT.fullmatch(text, before.end(), part.start()):
            break
        if part["number"].count(".") > 1 or not (part["scale"] or part["word"]):
            break
        if Decimal(in_units(part["number"], part["scale"])) >= scale_of(before["scale"]):
            break
        end += 1
    return end


def _summed(written: str, parts: tuple[Amount, ...]) -> Amount:
    total = canonical(format(sum((Decimal(part.value) for part in parts), Decimal(0)), "f"))
    money = any(part.money for part in parts)
    return Amount(written, total, total, money, parts[0].scale, percent=False)


def _is_range(text: str, first: re.Match[str], second: re.Match[str]) -> bool:
    if first["scale"] or first["word"] or first["percent"]:
        return False
    if not (second["scale"] or second["percent"] or second["word"]):
        return False
    if text[max(0, first.start() - 1) : first.start()] in {":", ".", "-", "/"}:
        return False  # The end of a time, a version or a date.
    if max(first["number"].count("."), second["number"].count(".")) > 1:
        return False
    low, high = Decimal(canonical(first["number"])), Decimal(canonical(second["number"]))
    if low >= high:
        return False
    between = text[first.end() : second.start()]
    if _BETWEEN.fullmatch(between):
        return _BETWEEN_BEFORE.search(text, 0, first.start()) is not None
    if not _RANGE.fullmatch(between):
        return False
    spaced_dash = between[0].isspace() and not any(c.isalpha() for c in between)
    return not spaced_dash or low * _LABEL_RATIO >= high


def _with_unit_of(second: Amount, first: Amount) -> Amount:
    value = first.number
    if second.scale:
        value = canonical(format(Decimal(first.number) * second.scale, "f"))
    return Amount(
        first.written,
        first.number,
        value,
        first.money or second.money,
        second.scale,
        second.percent,
    )


_UNIT_WORDS = {
    word: n
    for n, word in enumerate(
        (
            "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
            "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
            "seventeen", "eighteen", "nineteen",
        )
    )
}  # fmt: skip
_TENS_WORDS = {
    word: 10 * n
    for n, word in enumerate(
        ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"], 2
    )
}
_NUMBER_WORD = "|".join([*_UNIT_WORDS, *_TENS_WORDS, "hundred"])
_SAID_NUMBER = re.compile(
    rf"\b(?P<whole>(?:{_NUMBER_WORD})(?:[\s-]+(?:and[\s-]+)?(?:{_NUMBER_WORD}))*)"
    rf"(?:\s+(?:and\s+a\s+(?P<part>half|quarter)|point(?P<decimals>(?:\s+(?:{_NUMBER_WORD}))+)))?\b",
    re.IGNORECASE,
)
"""A number in English words: "forty five", "two and a half", "one point five"."""
_AND_A_PART = re.compile(r"(?<![\d.,])(\d+)\s+and\s+a\s+(half|quarter)\b", re.IGNORECASE)
""" "2 and a half crore", as a transcript often writes it."""
_PARTS = {"half": ".5", "quarter": ".25"}


def in_digits(text: str) -> str:
    """`text` with each number said in English words written in digits ("two and a half crore"
    as "2.5 crore"). Words that aren't one number ("five six") stay."""
    return _AND_A_PART.sub(_with_part, _SAID_NUMBER.sub(_digits_of, text))


def _with_part(match: re.Match[str]) -> str:
    return f"{match[1]}{_PARTS[match[2].casefold()]}"


def _digits_of(match: re.Match[str]) -> str:
    whole = _word_number(match["whole"])
    if whole is None:
        return match[0]
    if match["part"]:
        return f"{whole}{_PARTS[match['part'].casefold()]}"
    if match["decimals"]:
        decimals = [_UNIT_WORDS.get(word, 10) for word in match["decimals"].casefold().split()]
        if max(decimals) > 9:
            return match[0]
        return f"{whole}.{''.join(map(str, decimals))}"
    return str(whole)


def _word_number(words: str) -> int | None:
    """ "forty five" → 45, "one hundred and twenty" → 120; None if the words aren't one number
    ("five six")."""
    current: int | None = None
    for word in re.split(r"[\s-]+", words.casefold()):
        if word == "and":
            continue
        if word == "hundred":
            current = (current or 1) * 100
        elif word in _TENS_WORDS:
            if current is not None and current % 100:
                return None
            current = (current or 0) + _TENS_WORDS[word]
        else:
            unit = _UNIT_WORDS[word]
            if current is not None and current % 10:
                return None
            if current is not None and current % 100 and unit >= 10:
                return None
            current = (current or 0) + unit
    return current


def scale_of(word: str) -> int:
    """What a match of `SCALE` multiplies by."""
    return _SCALES[unicodedata.normalize("NFC", word).casefold()]


def in_units(number: str, scale: str | None) -> str:
    """`number` times its scale word, `canonical`. A version or section number ("1.29.3") has no
    value to scale: it stays as written."""
    value = canonical(number)
    if not scale or value.count(".") > 1:
        return value
    return canonical(format(Decimal(value) * scale_of(scale), "f"))


def canonical(number: str) -> str:
    """`number` (a match of `NUMBER`) one way: "1,50,000" and "150000" alike, "6.50" as "6.5",
    "040" as "40", and digits of any script as ASCII. A version ("1.29.0") keeps its zeros."""
    ascii_digits = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in number)
    # Indian and Western digit grouping both use commas, never a decimal point.
    ungrouped = ascii_digits.replace(",", "")
    if ungrouped.count(".") > 1:
        return ungrouped
    whole, _, fraction = ungrouped.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return f"{whole}.{fraction}" if fraction else whole


def figures(text: str) -> set[str]:
    """Every number in `text`, each `canonical`, whatever its scale."""
    return {canonical(n) for n in _NUMBER.findall(text)}
