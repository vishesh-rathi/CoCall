import pytest

from app.core.figures import amounts, canonical, figures, in_digits, readings


@pytest.mark.parametrize(
    ("written", "one_way"),
    [
        ("150000", "150000"),
        ("1,50,000", "150000"),
        ("150,000", "150000"),
        ("6.50", "6.5"),
        ("6.0", "6"),
        ("040", "40"),
        ("000", "0"),
        ("0.5", "0.5"),
        ("४०", "40"),
        ("૨૦.૫૦", "20.5"),
        ("1,234.500", "1234.5"),
        ("1.29.0", "1.29.0"),
    ],
)
def test_a_number_is_written_one_way_however_it_was_written(written: str, one_way: str) -> None:
    assert canonical(written) == one_way


def test_every_number_in_a_text_is_found_once() -> None:
    text = "Pro is 40 lakh, Enterprise ४० lakh; 1,50,000 seats at 6.50% from 05-Dec."

    assert figures(text) == {"40", "150000", "6.5", "5"}


def test_text_without_numbers_has_no_figures() -> None:
    assert figures("forty lakh, no digits here") == set()


@pytest.mark.parametrize(
    ("text", "value", "money"),
    [
        ("₹40 lakh", "4000000", True),
        ("Rs. 40,00,000", "4000000", True),
        ("40 lakh", "4000000", False),
        ("₹40L", "4000000", True),
        ("$5M", "5000000", True),
        ("5 m", "5", False),
        ("500 INR", "500", True),
        ("500/-", "500", True),
        ("40 हज़ार", "40000", False),
        ("40 ह\u095bार", "40000", False),
        ("40 லட்சத்துக்கு", "4000000", False),
        ("40 కోట్లు", "400000000", False),
        ("offers 3", "3", False),
        ("1.29.3 k", "1.29.3", False),
        ("₹1.000.000", "1.000.000", True),
        ("1.5 crore", "15000000", False),
    ],
)
def test_an_amount_is_read_in_units_however_it_is_written(
    text: str, value: str, money: bool
) -> None:
    [amount] = amounts(text)

    assert (amount.value, amount.money) == (value, money)


@pytest.mark.parametrize("text", ["12%", "12 percent", "12 per cent", "12 प्रतिशत", "12 ટકા"])
def test_a_percentage_is_told_from_a_count(text: str) -> None:
    [amount] = amounts(text)

    assert amount.percent


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("1 crore 20 lakh", ["12000000"]),
        ("₹1 lakh 20 thousand", ["120000"]),
        ("1 लाख 20 हज़ार", ["120000"]),
        ("1 thousand 200 rupees", ["1200"]),
        ("40 to 50 lakh", ["4000000", "5000000"]),
        ("40-50 lakh", ["4000000", "5000000"]),
        ("between 40 and 50 lakh", ["4000000", "5000000"]),
        ("10 to 15 percent", ["10", "15"]),
        # Neighbours that are no one amount, and no range.
        ("5 lakh 200 seats", ["500000", "200"]),
        ("20 lakh 1 crore", ["2000000", "10000000"]),
        ("40 lakh and 20 thousand", ["4000000", "20000"]),
        ("Option 2 - 40 lakh", ["2", "4000000"]),
        ("3 seats and 40 lakh", ["3", "4000000"]),
        ("at 3:30 to 40 lakh", ["3", "30", "4000000"]),
        ("50 to 40 lakh", ["50", "4000000"]),
    ],
)
def test_a_number_is_read_with_its_neighbours(text: str, values: list[str]) -> None:
    assert [amount.value for reading in readings(text) for amount in reading.meant] == values


def test_a_range_gives_its_first_number_the_percent_sign_of_its_second() -> None:
    [reading] = readings("10 to 15 percent")

    assert [amount.percent for amount in reading.meant] == [True, True]


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("two and a half crore", "2.5 crore"),
        ("2 and a half crore", "2.5 crore"),
        ("one point five crore", "1.5 crore"),
        ("one hundred and twenty seats", "120 seats"),
        ("thirty days", "30 days"),
        ("call five six", "call five six"),
        ("someone weighed the options", "someone weighed the options"),
    ],
)
def test_a_number_in_english_words_is_written_in_digits(said: str, written: str) -> None:
    assert in_digits(said) == written
