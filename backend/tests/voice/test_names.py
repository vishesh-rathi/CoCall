import pytest

from app.voice.names import spoken_name


@pytest.mark.parametrize(
    ("display", "said"),
    [
        ("Ravi", "Ravi"),
        ("ravi kumar", "Ravi"),
        ("RAVI KUMAR", "Ravi"),
        ("Dr. Neha Shah", "Neha"),
        ("R. Kumar", "Kumar"),
        ("Ravi (Acme Corp 2)", "Ravi"),
        ("Ravi | Acme", "Ravi"),
        ("रवि कुमार", "रवि"),
        ("D'Souza", "D'Souza"),
        ("", None),
        ("iPhone", None),
        ("Asha's iPhone", None),
        ("Meeting Room 4", None),
        ("ravi@acme.com", None),
        ("+91 98200 12345", None),
        ("https://evil.example", None),
        ("x" * 40, None),
    ],
)
def test_only_a_persons_first_name_is_said(display: str, said: str | None) -> None:
    assert spoken_name(display) == said


def test_two_people_of_one_name_are_told_apart() -> None:
    assert spoken_name("Ravi Kumar", ["Asha", "ravi shah"]) == "Ravi Kumar"
    assert spoken_name("Ravi Kumar", ["Asha Kumar"]) == "Ravi"
