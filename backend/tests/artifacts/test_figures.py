"""Unsupported Figures: an Artifact's amounts, percentages and dates are compared by value with
its sources, however each is written (ADR 0019)."""

from datetime import date

import pytest

from app.artifacts.figures import (
    KnownFigures,
    figure_of,
    finder,
    held,
    unsupported,
    unsupported_figure,
)

KNOWN = KnownFigures.of(
    [
        "Enterprise floor is 40,00,000 and the discount 12.5 percent",
        "Renewal on 05.12.2026",
        "Pro is Rs 850000 a year, support $12,000",
        "Setup fee ₹2 crore",
    ],
    [date(2026, 12, 14)],
)


@pytest.mark.parametrize(
    "text",
    [
        "We agreed ₹40 lakh for Enterprise.",
        "A 12.50% discount.",
        "Renewal on 5 December 2026.",
        "Renewal on 05-Dec-2026.",
        "Pro at ₹8.5 lakh.",
        "Support costs $12,000.",
        "A setup fee of ₹2 crore.",
        "We met on 14-Dec-2026.",
        "Three options, 2 weeks, version 3.",
        "₹४० lakh",
        "It offers 3 plans on Kubernetes 1.29.3 k8s nodes.",
        "₹40L for Enterprise.",
    ],
)
def test_a_figure_any_source_states_is_supported(text: str) -> None:
    assert unsupported(text, KNOWN) == []


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("A 15% uplift.", ["15%"]),
        ("We agreed ₹40 crore.", ["₹40 crore"]),
        ("Pro at ₹9 lakh and support $5k.", ["₹9 lakh", "$5k"]),
        ("Renewal on 06-Dec-2026.", ["06-Dec-2026"]),
        ("Discount of 20 percent", ["20 percent"]),
        ("Pro at 9,00,000 INR or 40,000 rupees", ["9,00,000 INR", "40,000 rupees"]),
        ("A **35**% cut.", ["35%"]),
    ],
)
def test_a_figure_no_source_states_is_flagged_as_written(text: str, flagged: list[str]) -> None:
    assert unsupported(text, KNOWN) == flagged


def test_plain_counts_are_not_figures() -> None:
    assert unsupported("Phase 2 has 14 steps over 3 months.", KnownFigures.of([])) == []


def test_a_day_said_without_its_year_is_known_in_the_calls_year_and_the_next() -> None:
    call = date(2026, 12, 10)
    known = KnownFigures.of(["I'll send it by Friday 12 December, then January 5th."], [call])

    assert unsupported("Due 12 December 2026", known) == []
    assert unsupported("Due 5 January 2027", known) == []
    assert unsupported("Due 12 December 2028", known) == ["12 December 2028"]
    assert unsupported("Due 13 December 2026", known) == ["13 December 2026"]


def test_a_day_without_a_year_implies_nothing_with_no_call_date() -> None:
    known = KnownFigures.of(["By 12 December"])

    assert unsupported("By 12 December 2026", known) == ["12 December 2026"]


def test_a_scaled_amount_does_not_support_its_unscaled_digits() -> None:
    known = KnownFigures.of(["The price is ₹40 lakh."])
    assert unsupported("₹40 or ₹40,00,000", known) == ["₹40"]


@pytest.mark.parametrize("written", ["December 25, 2026", "2026-12-25", "25th December 2026"])
def test_dates_are_compared_as_whole_calendar_values(written: str) -> None:
    assert unsupported(written, KnownFigures.of([])) == [written]
    known = KnownFigures.of([written])
    assert unsupported("25-Dec-2026", known) == []
    assert unsupported("₹25", known) == ["₹25"]


def test_a_version_number_is_not_a_numeric_cell() -> None:
    assert figure_of("1.2.3") is None


def test_a_date_with_an_explicit_year_cannot_support_another_year() -> None:
    known = KnownFigures.of(
        ["By December 5th, 2026 or the 6th of December 2026"], [date(2026, 1, 1)]
    )
    assert unsupported("5 December 2027", known) == ["5 December 2027"]
    assert unsupported("6 December 2026", known) == []
    assert unsupported("₹6", known) == ["₹6"]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Pay ₹5 now", True),
        ("Pay ₹50 lakh now", False),
        ("Pay ₹5 lakh now", False),
        ("Pay ₹5.50 now", False),
        ("Pay ₹5.", True),
    ],
)
def test_a_flagged_figure_is_found_only_where_it_stands_whole(text: str, found: bool) -> None:
    pattern = finder(["₹5"])

    assert pattern is not None
    assert bool(pattern.search(text)) is found
    assert held(["₹5"], [text]) == (("₹5",) if found else ())


@pytest.mark.parametrize(
    ("text", "currency"),
    [
        ("rs 40", "₹"),
        ("Rs. 40", "₹"),
        ("40 rupees", "₹"),
        ("40 dollars", "$"),
        ("EUR 40", "€"),
        ("40€", "€"),
        ("A$40", "A$"),
        ("AED 40", "AED"),
    ],
)
def test_a_cells_currency_is_read_before_or_after_its_number(text: str, currency: str) -> None:
    figure = figure_of(text)

    assert figure is not None and figure.currency is not None
    assert figure.currency.symbol == currency


@pytest.mark.parametrize("text", ["A 30% discount.", "30 percent off.", "30 प्रतिशत की छूट"])
def test_a_percentage_is_supported_only_by_a_percentage(text: str) -> None:
    known = KnownFigures.of(["Let's meet at 3:30 with 30 users."])

    assert unsupported(text, known) != []


@pytest.mark.parametrize(
    "source",
    [
        "We can give thirty percent.",
        "Somewhere between 30 and 40 percent.",
        "Plan,Discount (%)\nEnterprise,30",
    ],
)
def test_a_percentage_the_sources_state_however_they_put_it_is_supported(source: str) -> None:
    assert unsupported("A 30% discount.", KnownFigures.of([source])) == []


def test_a_price_said_without_a_currency_still_supports_an_amount() -> None:
    assert unsupported("₹30 a seat.", KnownFigures.of(["It's 30 a seat."])) == []


def test_a_typed_cell_or_chart_value_that_is_a_percentage_needs_one_too() -> None:
    bare = KnownFigures.of(["30 users."])

    assert unsupported_figure("30%", bare)
    assert unsupported_figure("30", bare, heading="Discount (%)")
    assert not unsupported_figure("30", bare, heading="Seats")
    assert not unsupported_figure("30%", KnownFigures.of(["A 30% cut."]))
