import pytest

from app.core.currencies import CURRENCIES, Currency, currency_of
from app.core.figures import amounts


def _spelt(field: str) -> list[tuple[Currency, str]]:
    return [(c, spelling) for c in CURRENCIES for spelling in getattr(c, field).split()]


@pytest.mark.parametrize(
    ("currency", "spelling"), [*_spelt("symbol"), *_spelt("also"), *_spelt("codes")]
)
def test_every_currency_is_read_before_a_number(currency: Currency, spelling: str) -> None:
    [amount] = amounts(f"It costs {spelling}40 a seat")

    assert (amount.money, amount.written) == (True, f"{spelling}40")
    assert currency_of(spelling) is currency


@pytest.mark.parametrize(
    ("currency", "spelling"), [*_spelt("symbol"), *_spelt("codes"), *_spelt("words")]
)
def test_every_currency_is_read_after_a_number(currency: Currency, spelling: str) -> None:
    [amount] = amounts(f"It costs 40 {spelling} a seat")

    assert (amount.money, amount.written) == (True, f"40 {spelling}")
    assert currency_of(spelling.upper()) is currency


@pytest.mark.parametrize("text", ["offers 3", "priced in USD. 5 seats", "40 audits", "40 sar"])
def test_a_word_beside_a_number_is_not_mistaken_for_a_currency(text: str) -> None:
    assert not any(amount.money for amount in amounts(text))


def test_no_two_currencies_share_a_spelling() -> None:
    spellings = [
        spelling.casefold()
        for field in ("symbol", "also", "codes", "words")
        for _, spelling in _spelt(field)
    ]

    assert len(spellings) == len(set(spellings))
