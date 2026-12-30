"""The independent last look before a model request leaves (ADR 0017)."""

import pytest

from app.privacy import Kind
from app.privacy.egress import leftovers


def left(text: str) -> list[tuple[Kind, str]]:
    return [(f.kind, text[f.start : f.end]) for f in leftovers(text)]


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("card 4111 1111 1111 1111", Kind.CARD, "4111 1111 1111 1111"),
        ("card 4111-1111-1111-1111 exp", Kind.CARD, "4111-1111-1111-1111"),
        ("rupay 6080 1234 5678 9015", Kind.CARD, None),
        ("aadhaar 2345 6789 0124", Kind.AADHAAR, "2345 6789 0124"),
        (
            "aadhaar \uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff10\uff11\uff12\uff14",
            Kind.AADHAAR,
            "\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff10\uff11\uff12\uff14",
        ),
        ("mail rahul@acme.in", Kind.EMAIL, "rahul@acme.in"),
        ("mail rahul at gmail dot com", Kind.EMAIL, "rahul at gmail dot com"),
        ("key AKIAIOSFODNN7EXAMPLE", Kind.CREDENTIAL, "AKIAIOSFODNN7EXAMPLE"),
        ("key sk-ant-api03-abcdefghijklmnopqrstuvwxyz", Kind.CREDENTIAL, None),
        ("-----BEGIN PRIVATE KEY-----\nMIIE", Kind.CREDENTIAL, "-----BEGIN PRIVATE KEY"),
    ],
)
def test_what_must_never_leave_is_found(text: str, kind: Kind, value: str | None) -> None:
    [(found_kind, found_value)] = left(text)

    assert found_kind is kind
    if value is not None:
        assert found_value == value


@pytest.mark.parametrize(
    "text",
    [
        "₹40,00,000 for 1200 seats from 05-Dec-2026; ARR 12500000",
        "order 4111 1111 1111 1112 shipped",  # fails Luhn
        "invoice 1234 5678 9012",  # fails Verhoeff
        "<CARD_1>, <AADHAAR_2>, <EMAIL_1>, <CREDENTIAL_3>",
        "50100123456780 units shipped",
    ],
)
def test_ordinary_text_and_placeholders_pass(text: str) -> None:
    assert left(text) == []
