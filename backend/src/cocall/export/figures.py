"""The guard that keeps facts and figures in a Clean Export exactly as spoken."""

import re
from decimal import Decimal, InvalidOperation

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def same_numbers(spoken: str, cleaned: str) -> bool:
    """Whether both texts state the same numbers, however they are grouped or repeated.

    Sets, not counts: dropping a repeated false start ("20, 20 lakh") is fine.
    """
    return _numbers(spoken) == _numbers(cleaned)


def _numbers(text: str) -> frozenset[Decimal | str]:
    return frozenset(_value(match) for match in _NUMBER.findall(text))


def _value(number: str) -> Decimal | str:
    # Commas group digits both ways (1,500,000 and 1,50,000), so they carry no value.
    digits = number.replace(",", "")
    try:
        return Decimal(digits).normalize()
    except InvalidOperation:
        return digits
