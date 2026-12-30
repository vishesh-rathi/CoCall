"""The last look at a model request before it leaves (ADR 0017): a second, independent check
for what must never reach a provider, run on the text `redaction` already replaced.

Independent on purpose: plain patterns and checksums, no Presidio, no scores, no context words,
so a gap in one (a threshold, a recognizer's quirk) is not a gap in the other. It reads text as
`normalising` does, so spoken or disguised digits don't pass it either. What it finds is
replaced like anything else and logged as an error: it means the detectors missed it.
"""

import re
from collections.abc import Iterator

from app.privacy.detection import Found, Kind, are_prices, is_years
from app.privacy.normalising import normalised

_CARD = re.compile(r"(?<!\d)(?<!\d[.,])(?:\d[ .-]?){12,18}\d(?![.,]?\d)")
_CARD_PREFIXES = re.compile(r"^(?:4|5[1-5]|2[2-7]|3[47]|3[0689]|6[0245]|35|81|82|508|60|65)")
"""Visa, Mastercard, Amex, Diners, Discover, JCB, RuPay: what a 13-19 digit number has to
begin with to be a card, so an order number that happens to pass Luhn rarely is one."""
_AADHAAR = re.compile(r"(?<!\d)(?<!\d[.,])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![.,]?\d)")
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.I)
_CREDENTIALS = re.compile(
    "|".join(
        [
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY",
            r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b",
            r"\bsk-[\w-]{20,}",
            r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}",
            r"\bgh[pousr]_[A-Za-z0-9]{30,}",
            r"\bgithub_pat_\w{40,}",
            r"\bglpat-[\w-]{20}",
            r"\bxox[abposr]-[\w-]{10,}",
            r"\bAIza[\w-]{35}",
            r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}",
            r"\brzp_(?:live|test)_[A-Za-z0-9]{14,}",
            r"\bhf_[A-Za-z0-9]{30,}",
            r"\bya29\.[\w-]{20,}",
            r"\bGOCSPX-[\w-]{20,}",
            r"\bSG\.[\w-]{22}\.[\w-]{43}",
        ]
    )
)

_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def leftovers(text: str) -> list[Found]:
    """What in `text` must not leave: card numbers (Luhn), Aadhaar numbers (Verhoeff), email
    addresses and credentials, in order, none overlapping, where they stand in `text`."""
    read = normalised(text)
    found = sorted(
        (Found(kind, *read.span(start, end)) for kind, start, end in _candidates(read.text)),
        key=lambda f: (f.start, -f.end),
    )
    kept: list[Found] = []
    for candidate in found:
        if not kept or candidate.start >= kept[-1].end:
            kept.append(candidate)
    return kept


def _candidates(text: str) -> Iterator[tuple[Kind, int, int]]:
    for match in _CREDENTIALS.finditer(text):
        yield Kind.CREDENTIAL, match.start(), match.end()
    for match in _EMAIL.finditer(text):
        yield Kind.EMAIL, match.start(), match.end()
    for match in _CARD.finditer(text):
        digits = _digits(match[0])
        if _CARD_PREFIXES.match(digits) and 13 <= len(digits) <= 19 and _luhn(digits):
            yield Kind.CARD, match.start(), match.end()
    for match in _AADHAAR.finditer(text):
        ordinary = is_years(match[0]) or are_prices(text, match.start(), match.end())
        if not ordinary and _verhoeff(_digits(match[0])):
            yield Kind.AADHAAR, match.start(), match.end()


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def _luhn(digits: str) -> bool:
    total = 0
    for n, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if n % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _verhoeff(digits: str) -> bool:
    check = 0
    for n, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[n % 8][int(digit)]]
    return check == 0
