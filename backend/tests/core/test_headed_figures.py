"""Figures whose unit a document gives once, in a heading or label."""

import pytest

from app.core.headed_figures import headed_amounts


def read(text: str) -> list[tuple[str, bool]]:
    return [(amount.value, amount.percent) for amount in headed_amounts(text)]


@pytest.mark.parametrize(
    ("text", "amounts"),
    [
        ("Plan,Price (₹ lakh)\nPro,40", [("4000000", False)]),
        ("Plan,Price in lakhs,Seats\nPro,40,50", [("4000000", False)]),
        ("| Plan | ₹ Cr |\n|---|---|\n| Pro | 1.2 |", [("12000000", False)]),
        ("Plan,Discount %\nPro,12", [("12", True)]),
        ("Plan,Pro,Enterprise\nDiscount (%),12,15", [("12", True), ("15", True)]),
        ("₹ crore,FY25,FY26\nRevenue,40,52", [("400000000", False), ("520000000", False)]),
        ("₹ crore,2025,2026\nRevenue,40,52", [("400000000", False), ("520000000", False)]),
        ("All figures in ₹ lakh\n\nPlan,Price\nPro,40", [("4000000", False)]),
        ("Price (USD millions)\nPro: 40", [("40000000", False)]),
    ],
)
def test_a_bare_number_takes_the_unit_of_its_heading(
    text: str, amounts: list[tuple[str, bool]]
) -> None:
    assert read(text) == amounts


@pytest.mark.parametrize(
    "text",
    [
        "Plan,Price\nPro,40",
        "We saved our customers lakhs\nSeats: 40",
        "Pro is 40 lakh\nSeats: 50",
        "Plan,Pro 40 lakh\nSeats,50",
        "All figures in ₹ lakh\n# Seats\nPro: 40",
        "Plan,Version (₹ lakh)\nPro,1.29.3",
    ],
)
def test_a_number_no_heading_gives_a_unit_has_none(text: str) -> None:
    assert read(text) == []


def test_a_headings_unit_ends_with_the_table_it_heads() -> None:
    assert read("Prices in ₹ lakh\nPro,40\n\nPlan,Seats\nPro,50") == [("4000000", False)]
