"""Deterministic checks on what the judge says, after the model: a quote must really be in the
source it names, and a correction may only state figures that the evidence or the Claim holds.

Both guard against false Corrections: a model, or text injected into a document, page or the
call, can make the judge say anything, but not make a quote appear where it isn't.
"""

import re
import unicodedata

from app.core.figures import Amount, amounts, in_digits, readings

MIN_QUOTE_CHARS = 8
"""A Finding's quote must be at least this long to count as evidence."""

_SPACE = re.compile(r"\s+")
_LINE_BREAK_HYPHEN = re.compile(r"(\w)-\s*\n\s*(\w)")
_QUOTES = (0x2018, 0x2019, 0x201A, 0x2032)  # curly and low single quotes, prime
_DOUBLE_QUOTES = (0x201C, 0x201D, 0x201E, 0x2033)  # curly and low double quotes, double prime
_DASHES = (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)  # hyphens, en and em dash, minus
_INVISIBLE = (0x00AD, 0x200B, 0x200C, 0x200D, 0xFEFF)  # soft hyphen, zero-width characters
_LOOKALIKES: dict[int, str | None] = {
    **dict.fromkeys(_QUOTES, "'"),
    **dict.fromkeys(_DOUBLE_QUOTES, '"'),
    **dict.fromkeys(_DASHES, "-"),
    **dict.fromkeys(_INVISIBLE, None),
    0x00A0: " ",  # no-break space
}


def quote_found(quote: str, text: str, *, min_chars: int) -> bool:
    """Whether `quote` appears in `text`, allowing only for differences of spacing, case,
    typographic quotes and dashes, invisible characters, and words hyphenated across lines.
    Neither end may cut a number: "5,00,000" is not in "15,00,000"."""
    needle, haystack = comparable(quote), comparable(text)
    if len(needle) < min_chars:
        return False
    start = haystack.find(needle)
    while start != -1:
        if not (_cuts_number(haystack, start) or _cuts_number(haystack, start + len(needle))):
            return True
        start = haystack.find(needle, start + 1)
    return False


def _cuts_number(text: str, at: int) -> bool:
    """Whether splitting `text` before index `at` splits a number in two."""
    spans = ((at - 1, at + 1), (at - 2, at + 1), (at - 1, at + 2))
    return any(
        start >= 0 and end <= len(text) and _NUMBER_JOIN.fullmatch(text, start, end) is not None
        for start, end in spans
    )


_NUMBER_JOIN = re.compile(r"\d[.,]?\d")
_MAX_WIDENED_CHARS = 300
_SENTENCE = re.compile(r"[^\n.!?।]*(?:[.!?](?!\s|$)[^\n.!?।]*)*[.!?।]?")


def widened(quote: str, text: str, *, min_chars: int) -> str:
    """`quote`, or, when it is too short to be evidence alone ("30 days", "₹4,999") and stands in
    `text` exactly once as words of its own, the sentence or row it stands in. Short quotes are
    refused because they may match by chance; one that can only be from one place can't."""
    words = quote.split()
    if not words or len(comparable(quote)) >= min_chars:
        return quote
    spaced = r"\s+".join(map(re.escape, words))
    found = list(re.finditer(rf"(?<!\w)(?<!\d[.,]){spaced}(?!\w|[.,]\d)", text, re.IGNORECASE))
    if len(found) != 1:
        return quote
    for sentence in _SENTENCE.finditer(text):
        if sentence.start() <= found[0].start() and found[0].end() <= sentence.end():
            whole = sentence[0].strip()
            return whole if len(whole) <= _MAX_WIDENED_CHARS else quote
    return quote


def comparable(text: str) -> str:
    text = _LINE_BREAK_HYPHEN.sub(r"\1\2", text)
    text = unicodedata.normalize("NFKC", text).translate(_LOOKALIKES).casefold()
    return _SPACE.sub(" ", text).strip()


def figures_backed(statement: str, *evidence: str) -> bool:
    """Whether every figure in `statement` appears in some piece of `evidence`: ₹40 lakh doesn't
    back ₹40 crore, but a bare 40 does (a table under "₹ crore"), and so does ₹40 crore a bare
    40 ("40 to 50 crore"). "1 crore 20 lakh" backs ₹1.2 crore, and "thirty days" 30 days; a
    number in words is never bare, as "one" is in half of what people say."""
    found = [amount for text in evidence for amount in amounts(text)]
    read = [
        amount
        for text in evidence
        for reading in readings(in_digits(text))
        for amount in (*reading.meant, *reading.written)
    ]
    values = {amount.value for amount in (*found, *read)}
    numbers = {amount.number for amount in (*found, *read)}
    unscaled = {amount.number for amount in found if not amount.scale}

    def backed(amount: Amount) -> bool:
        return amount.value in values or amount.number in (unscaled if amount.scale else numbers)

    return all(
        all(map(backed, reading.meant)) or all(map(backed, reading.written))
        for reading in readings(statement)
    )
