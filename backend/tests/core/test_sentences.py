import pytest

from app.core.sentences import cut


@pytest.mark.parametrize(
    ("text", "whole", "rest"),
    [
        (
            "It's ₹3.5 lakh. Rs.40 is the fee!  Next?\nDone",
            ["It's ₹3.5 lakh. ", "Rs.40 is the fee!  ", "Next?\n"],
            "Done",
        ),
        ("It is Rs. 40 lakh. ", ["It is Rs. 40 lakh. "], ""),
        ("Ask A. Kumar by Jan. 15. Then", ["Ask A. Kumar by Jan. 15. "], "Then"),
        ("No. We can't.", ["No. "], "We can't."),
        ("See clause no. 5. Next", ["See clause no. 5. "], "Next"),
        ("No. ", [], "No. "),  # Perhaps "No. 5": the next character decides.
        ("I can confirm ", [], "I can confirm "),
        ('He said "yes." Then left.', ['He said "yes." '], "Then left."),
        ("यह ₹40 लाख है। और", ["यह ₹40 लाख है। "], "और"),
        ("", [], ""),
    ],
)
def test_text_is_cut_where_its_sentences_end(text: str, whole: list[str], rest: str) -> None:
    assert cut(text) == (whole, rest)
