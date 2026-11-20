"""The guard that keeps facts and figures in a Clean Export exactly as spoken.

A figure is a number in digits with the scale or unit word after it ("20 lakh", "18%").
Numbers spoken as words ("twenty lakh", "bees") are not figures here, so they remain uncaught.
"""

import re
import unicodedata
from decimal import Decimal, InvalidOperation

_SCALE_SPELLINGS: dict[str, tuple[str, ...]] = {
    "hundred": ("hundred", "hundreds", "sau", "सौ"),
    "thousand": ("thousand", "thousands", "hazaar", "hazar", "hajar", "हज़ार", "हजार"),
    "lakh": ("lakh", "lakhs", "lac", "lacs", "लाख"),
    "crore": ("crore", "crores", "karod", "karor", "करोड़", "करोड"),
    "million": ("million", "millions"),
    "billion": ("billion", "billions"),
    "percent": ("%", "percent", "per cent", "pratishat", "प्रतिशत"),
}
_SCALES = {
    spelling: scale for scale, spellings in _SCALE_SPELLINGS.items() for spelling in spellings
}
_SPELLINGS = "|".join(
    re.escape(spelling).replace(r"\ ", r"\s+")
    for spelling in sorted(_SCALES, key=len, reverse=True)
)
_FIGURE = re.compile(
    rf"(?P<number>\d+(?:[.,]\d+)*)(?:\s*(?P<scale>{_SPELLINGS})(?![^\W\d_]))?", re.IGNORECASE
)

type _Figure = tuple[Decimal | str, str | None]


def same_numbers(spoken: str, cleaned: str) -> bool:
    """Whether both texts state the same figures, however they are grouped or repeated.

    Sets, not counts: dropping a repeated false start ("20, 20 lakh") is fine.
    """
    return _figures(spoken) == _figures(cleaned)


def _figures(text: str) -> frozenset[_Figure]:
    # Devanagari nukta letters (ज़, ड़) come both precomposed and decomposed.
    figures = {_figure(match) for match in _FIGURE.finditer(unicodedata.normalize("NFD", text))}
    scaled = {value for value, scale in figures if scale is not None}
    # A bare number repeating a scaled one is a false start ("20, 20 lakh"), not a figure.
    return frozenset((value, scale) for value, scale in figures if scale or value not in scaled)


def _figure(match: re.Match[str]) -> _Figure:
    scale = match["scale"]
    if scale is None:
        return _value(match["number"]), None
    return _value(match["number"]), _SCALES[re.sub(r"\s+", " ", scale.lower())]


def _value(number: str) -> Decimal | str:
    # Commas group digits both ways (1,500,000 and 1,50,000), so they carry no value.
    digits = number.replace(",", "")
    try:
        return Decimal(digits).normalize()
    except InvalidOperation:
        return digits
