import pytest

from app.core.chat import addressed_to


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Ravi", "To Ravi: 40 lakh."),
        ("  Ravi\n Kumar ", "To Ravi Kumar: 40 lakh."),
        ("", "40 lakh."),
        ("N" * 60, f"To {'N' * 39}…: 40 lakh."),
    ],
)
def test_an_answer_names_who_it_is_for_on_one_line(name: str, text: str) -> None:
    assert addressed_to(name, "40 lakh.") == text
