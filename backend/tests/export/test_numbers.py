"""The number guard: a cleaned or translated line must state the numbers the speaker said."""

import pytest

from app.core.dates import days_in
from app.export.numbers import keeps_numbers, same_numbers


@pytest.mark.parametrize(
    ("original", "rewritten"),
    [
        ("Enterprise is 40 lakh", "Enterprise is 40 lakh."),
        ("umm 20, 20 lakh for Pro", "20 lakh for Pro"),
        ("₹1,50,000 per seat", "₹1,50,000 per seat"),
        ("1,50,000", "150000"),
        ("1,500,000", "15,00,000"),
        ("price 1.50", "price 1.5"),
        ("price 2.0", "price 2"),
        ("बीस नहीं, २० लाख", "20 lakh"),
        ("૨૦ લાખ", "२० लाख"),
        ("on 20.11.2026", "on 20.11.2026"),
        ("on 20.11.2026", "on 20-Nov-2026"),
        ("5 दिसंबर 2026 को", "05-Dec-2026 को"),
        ("२० नवंबर २०२६", "20 November, 2026"),
        ("on 20/11/2026", "on 20-11-2026"),
        ("It is on 05-Dec-2026.", "It's on 5 December 2026."),  # a date ending a sentence
        ("no numbers here", "No numbers here."),
        ("40 हज़ार यूज़र", "40,000 users"),
        ("दो लोग आएंगे", "2 people will come"),
        ("पहला पॉइंट", "1st point"),
        ("5 लोग", "five people"),
        ("", ""),
    ],
)
def test_the_same_numbers_however_they_are_written_pass(original: str, rewritten: str) -> None:
    assert same_numbers(original, rewritten)


@pytest.mark.parametrize(
    ("original", "rewritten"),
    [
        ("Enterprise is 40 lakh", "Enterprise is 30 lakh"),
        ("40 lakh", "40 lakh and 5 seats"),
        ("40 lakh and 5 seats", "40 lakh and seats"),
        ("price 1.5", "price 15"),
        ("on 20.11.2026", "on 21.11.2026"),
        ("on 20.11.2026", "on 20-Dec-2026"),
        ("२० लाख", "21 lakh"),
        ("10%", "100%"),
        ("40 lakh per year", "40 per year"),
        ("40 लाख", "40 crore"),
        ("no numbers", "1 number"),
        ("दो लोग आएंगे", "3 people will come"),
        ("40 हज़ार यूज़र", "40 users"),
        ("40 हज़ार यूज़र", "4,000 users"),
    ],
)
def test_a_changed_added_or_dropped_number_fails(original: str, rewritten: str) -> None:
    assert not same_numbers(original, rewritten)


def test_a_date_and_the_number_it_looks_like_are_kept_apart() -> None:
    assert not same_numbers("on 20.11.2026", "on 20.112026")


def test_an_impossible_date_is_compared_as_written() -> None:
    assert same_numbers("on 31.02.2026", "on 31.02.2026")
    assert not same_numbers("on 31.02.2026", "on 31-Feb-2026")


@pytest.mark.parametrize(
    ("original", "rewritten"),
    [
        ("budget chaalees lakh", "budget ₹40 lakh"),  # a number said in words, now in digits
        ("पाँच दिसंबर को साढ़े तीन बजे", "05-Dec-2026 को 3:30 बजे"),
        ("umm 20, 20 lakh", "₹20 lakh"),
        ("meeting on 20.11.2026", "meeting on 20-Nov-2026"),
        ("10% to 15% of 40 lakh to 50 lakh", "10-15% of 40-50 lakh"),
    ],
)
def test_a_cleaned_line_may_write_numbers_said_in_words_in_digits(
    original: str, rewritten: str
) -> None:
    assert keeps_numbers(original, rewritten)


@pytest.mark.parametrize(
    ("original", "rewritten"),
    [
        ("budget 40 lakh", "budget ₹45 lakh"),
        ("40 lakh and 5 seats", "40 lakh and seats"),
        ("40 lakh", "₹4,000,000"),  # converted, so the speaker's figure is gone
        ("on 20.11.2026", "on 21-Nov-2026"),
        ("₹40 lakh per year", "₹40 per year"),
        ("a 10% cut", "a cut of 10"),
    ],
)
def test_a_cleaned_line_may_not_change_or_drop_a_number(original: str, rewritten: str) -> None:
    assert not keeps_numbers(original, rewritten)


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("by Friday 12 December", [(12, 12)]),
        ("12th of Dec and December 19th", [(12, 12), (12, 19)]),
        ("मंगलवार 5 दिसंबर", [(12, 5)]),
        ("12 December 2026", []),
        ("12 May, 2027", []),
        ("the Mayor 5 decided 12 decks", []),
        ("sometime in January", []),
    ],
)
def test_days_named_without_a_year_are_found(text: str, days: list[tuple[int, int]]) -> None:
    assert days_in(text) == days


def test_long_identifiers_differ_even_beyond_decimal_context_precision() -> None:
    assert not same_numbers("123456789012345678901234567891", "123456789012345678901234567892")
