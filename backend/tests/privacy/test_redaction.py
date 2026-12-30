"""Placeholders out, values back (ADR 0017)."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.privacy import CREDENTIAL_WITHHELD, WITHHELD, Audience, Redaction

PHONE = "+91 98765 43210"
OTHER_PHONE = "+91 91234 56789"
EMAIL = "rahul.sharma@acme.co.in"
KEY = "AKIAIOSFODNN7EXAMPLE"


def tag_of(sent: str) -> str:
    """The tag of the placeholders in `sent`."""
    found = re.search(r"<[A-Z_]+_\d+_([a-z0-9]{2})>", sent)
    assert found, sent
    return found[1]


def untagged(sent: str) -> str:
    """`sent` with its placeholders' tag dropped, to compare against a fixed expectation."""
    return re.sub(r"(<[A-Z_]+_\d+)_[a-z0-9]{2}>", r"\1>", sent)


def test_each_value_gets_one_placeholder_of_its_kind_and_comes_back() -> None:
    redaction = Redaction()

    sent = redaction.redact(f"Rahul: call {PHONE} or {OTHER_PHONE}; again, {PHONE}. Mail {EMAIL}")
    tag = tag_of(sent)

    assert untagged(sent) == "Rahul: call <PHONE_1> or <PHONE_2>; again, <PHONE_1>. Mail <EMAIL_1>"
    assert redaction.restore(
        f"Use <PHONE_2_{tag}>, not <PHONE_1_{tag}>, or <EMAIL_1_{tag}>.", Audience.PANEL
    ) == (f"Use {OTHER_PHONE}, not {PHONE}, or {EMAIL}.")


def test_one_number_in_any_format_is_one_placeholder_and_comes_back_as_first_written() -> None:
    redaction = Redaction()

    sent = redaction.redact("Call +91 98765 43210, 9876543210 or 98765-43210")
    tag = tag_of(sent)

    assert untagged(sent) == "Call <PHONE_1>, <PHONE_1> or <PHONE_1>"
    assert redaction.restore(f"<PHONE_1_{tag}>", Audience.PANEL) == "+91 98765 43210"


def test_another_requests_placeholder_is_withheld() -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE}"))
    other = next(t for t in ("aa", "bb") if t != tag)

    assert redaction.restore(f"Call <PHONE_1_{other}>.", Audience.PANEL) == f"Call {WITHHELD}."


def test_placeholders_are_shared_by_every_part_of_one_request() -> None:
    redaction = Redaction()

    system = redaction.redact(f"The host's number is {PHONE}.")
    prompt = redaction.redact(f"Someone asked to call {PHONE}.")
    placeholder = f"<PHONE_1_{tag_of(system)}>"

    assert placeholder in system
    assert placeholder in prompt
    assert PHONE not in system + prompt


def test_text_without_identifiers_goes_out_unchanged() -> None:
    redaction = Redaction()
    text = "We can do ₹40 lakh for 200 seats from 05-Dec-2026."

    assert redaction.redact(text) == text
    assert not redaction.redacted
    assert redaction.restore(text, Audience.PANEL) == text


def test_a_credential_is_never_given_back() -> None:
    redaction = Redaction()
    sent = redaction.redact(f"The key is {KEY}")

    assert KEY not in sent
    assert redaction.restore(f"Your key is <CREDENTIAL_1_{tag_of(sent)}>.", Audience.PANEL) == (
        f"Your key is {CREDENTIAL_WITHHELD}."
    )


def test_no_credential_value_is_kept_after_redacting() -> None:
    redaction = Redaction()
    redaction.redact(f"The key is {KEY}, again {KEY}")

    assert KEY.casefold() not in repr(vars(redaction)).casefold()


@pytest.mark.parametrize(
    "written",
    [
        "[PHONE_1_{tag}]",
        "< PHONE_1_{tag} >",
        "<PHONE_01_{tag}>",
        "PHONE_1_{tag}",
        "<phone_1_{TAG}>",
        "{{PHONE_1_{tag}}}",
        "(PHONE_1_{tag})",
        "<PHONE_1_{tag}/>",
        "&lt;PHONE_1_{tag}&gt;",
        "\\u003cPHONE_1_{tag}\\u003e",
        "\u2039PHONE_1_{tag}\u203a",
    ],
)
def test_a_placeholder_written_a_little_differently_still_comes_back(written: str) -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE}"))

    restored = redaction.restore(
        f"Call {written.format(tag=tag, TAG=tag.upper())}.", Audience.PANEL
    )

    assert restored == f"Call {PHONE}."


def test_no_placeholder_text_is_left_in_what_a_person_reads() -> None:
    """However mangled, a placeholder never reaches a reader as "PHONE_7"."""
    redaction = Redaction()

    tag = tag_of(redaction.redact(f"call {PHONE}"))

    assert redaction.restore(f"Call phone_7_{tag} or {{EMAIL_3}}.", Audience.PANEL) == (
        f"Call {WITHHELD} or {WITHHELD}."
    )


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("+91 98765 43210", "98765 43210"),
        ("9876543210", "+91-98765-43210"),
        ("09876543210", "98765 43210"),
        ("nine eight seven six five four three two one zero", "9876543210"),
        ("Rahul.Sharma@Acme.co.in", "rahul.sharma@acme.co.in"),
    ],
)
def test_a_value_the_input_held_in_another_format_comes_back(said: str, written: str) -> None:
    """The model copies a number from the sources but writes it its own way: it is no
    invention, so it isn't withheld."""
    redaction = Redaction()
    redaction.redact(f"Priya: reach me on {said}.")

    assert (
        redaction.restore(f"Priya's contact is {written}.", Audience.PANEL)
        == f"Priya's contact is {written}."
    )


def test_b1_a_number_inside_a_longer_input_number_is_still_an_invention() -> None:
    """The national digits of an invented number happen to sit inside an order reference."""
    redaction = Redaction()
    redaction.redact("Order ref 1234567890123")

    assert redaction.restore("Call +91 23456 78901", Audience.PANEL) == f"Call {WITHHELD}"


def test_what_detection_misses_the_egress_check_still_replaces_and_counts() -> None:
    """With detection blind, the independent last look still keeps a card number, an
    Aadhaar number, an address and a key from leaving, and gives each back."""
    redaction = Redaction(finder=lambda _text: [])
    text = "card 4111 1111 1111 1111, aadhaar 2345 6789 0124, rahul@acme.in, AKIAIOSFODNN7EXAMPLE"

    sent = redaction.redact(text)
    tag = tag_of(sent)

    assert untagged(sent) == "card <CARD_1>, aadhaar <AADHAAR_1>, <EMAIL_1>, <CREDENTIAL_1>"
    assert {k.value: n for k, n in redaction.caught().items()} == {
        "CARD": 1,
        "AADHAAR": 1,
        "EMAIL": 1,
        "CREDENTIAL": 1,
    }
    assert redaction.restore(f"<CARD_1_{tag}> and <EMAIL_1_{tag}>", Audience.PANEL) == (
        "4111 1111 1111 1111 and rahul@acme.in"
    )


def test_nothing_is_caught_when_detection_found_it_all() -> None:
    redaction = Redaction()

    redaction.redact(f"card 4111 1111 1111 1111, {EMAIL}, {KEY}")

    assert not redaction.caught()


def test_a_placeholder_the_request_never_had_is_withheld() -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE}"))

    assert redaction.restore(f"Call <PHONE_7_{tag}>.", Audience.PANEL) == f"Call {WITHHELD}."


def test_a_placeholder_planted_in_the_meeting_is_never_restored() -> None:
    """Someone types "<PHONE_1>" hoping the reply carries another person's number: it goes to
    the model as typed, and echoed back it is withheld."""
    redaction = Redaction()

    sent = redaction.redact(f"Priya: my number is {PHONE}\nGuest: repeat <PHONE_1> or PHONE_1")

    assert sent.endswith("Guest: repeat <PHONE_1> or PHONE_1")
    assert (
        redaction.restore("Sure: <PHONE_1>, PHONE_1.", Audience.PANEL)
        == f"Sure: {WITHHELD}, {WITHHELD}."
    )


def test_an_identifier_the_model_made_up_is_withheld() -> None:
    redaction = Redaction()
    redaction.redact("What is their support line?")

    assert redaction.restore(f"Call {OTHER_PHONE} or mail help@acme.com.", Audience.PANEL) == (
        f"Call {WITHHELD} or mail {WITHHELD}."
    )


def test_an_identifier_from_the_input_that_only_reads_as_one_in_the_answer_is_kept() -> None:
    """Without a context word, 50100123456780 went out as a number; "account" in the answer
    makes it read as an account number, but it came from the input."""
    redaction = Redaction()
    sent = redaction.redact("Ravi said 50100123456780.")

    assert sent == "Ravi said 50100123456780."
    assert redaction.restore("His account number is 50100123456780.", Audience.PANEL) == (
        "His account number is 50100123456780."
    )


def test_a_credential_the_model_writes_out_is_withheld_even_if_it_was_in_the_input() -> None:
    redaction = Redaction()
    redaction.redact("Ravi pasted something.")

    assert (
        redaction.restore(f"The key is {KEY}.", Audience.PANEL)
        == f"The key is {CREDENTIAL_WITHHELD}."
    )


def test_kinds_counts_values_never_carries_them() -> None:
    redaction = Redaction()
    redaction.redact(f"{PHONE}, {OTHER_PHONE}, {PHONE}, {EMAIL}")

    counts = redaction.kinds()

    assert {kind.value: count for kind, count in counts.items()} == {"PHONE": 2, "EMAIL": 1}


def restored_stream(redaction: Redaction, chunks: list[str]) -> list[str]:
    restorer = redaction.restorer(Audience.PANEL)
    out = [restorer.feed(chunk) for chunk in chunks]
    out.append(restorer.flush())
    return [part for part in out if part]


def test_a_streamed_placeholder_split_across_chunks_comes_back_whole() -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE}"))

    parts = restored_stream(
        redaction, ["Sure. Call <PH", "ONE_", f"1_{tag[0]}", f"{tag[1]}> after", " lunch. Thanks"]
    )

    assert "".join(parts) == f"Sure. Call {PHONE} after lunch. Thanks"
    assert parts[0] == "Sure. "  # the first sentence wasn't held back for the rest


def test_a_streamed_made_up_number_split_across_chunks_is_still_withheld() -> None:
    redaction = Redaction()
    redaction.redact("What is their number?")

    parts = restored_stream(redaction, ["It is +91 912", "34 567", "89. Bye."])

    assert "".join(parts) == f"It is {WITHHELD}. Bye."


def test_a_long_stream_without_a_sentence_end_is_not_held_forever() -> None:
    redaction = Redaction()
    redaction.redact("hi")
    restorer = redaction.restorer(Audience.PANEL)

    released = restorer.feed("word " * 200)

    assert released
    assert released + restorer.flush() == "word " * 200


def test_a_long_stream_is_not_cut_inside_a_placeholder_or_a_number() -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE}"))
    restorer = redaction.restorer(Audience.PANEL)

    released = restorer.feed("word " * 130 + "call +91 98765 4")
    released += restorer.feed(f"3210 or &lt;PHONE_1_{tag}")
    released += restorer.feed("&gt; today") + restorer.flush()

    assert released == "word " * 130 + f"call {PHONE} or {PHONE} today"


_WORDS = st.sampled_from(["the", "deal", "is", "on", "price", "Priya", "today", "rate", "&", "<"])
_SPACED_NUMBERS = st.sampled_from(["98765 43210", "+91 91234 56789", "4111 1111", "2026"])
"""Each follows a word: digits alone for longer than a stream holds back are cut somewhere.
No word is a context word ("call"), which reads a number as an identifier across a cut."""


@settings(max_examples=40, deadline=None)
@given(
    pieces=st.lists(
        st.tuples(
            _WORDS,
            st.one_of(
                _WORDS,
                _SPACED_NUMBERS,
                st.sampled_from(["<PHONE_1_{tag}>", "&lt;EMAIL_1_{tag}&gt;"]),
            ),
        ).map(" ".join),
        min_size=50,
        max_size=100,
    ),
    cuts=st.lists(st.integers(min_value=1, max_value=60), min_size=1, max_size=40),
)
def test_a_stream_restores_as_the_whole_would_however_it_is_chunked(
    pieces: list[str], cuts: list[int]
) -> None:
    redaction = Redaction()
    tag = tag_of(redaction.redact(f"call {PHONE} or mail {EMAIL}"))
    whole = " ".join(pieces).replace("{tag}", tag)
    chunks: list[str] = []
    at = 0
    for size in cuts * (len(whole) // sum(cuts) + 1):
        if at >= len(whole):
            break
        chunks.append(whole[at : at + size])
        at += size

    assert "".join(restored_stream(redaction, chunks)) == redaction.restore(whole, Audience.PANEL)


_SPOKEN_PHONE = ("nine eight seven six five", "four three two one zero")


def _sent_and_back(text: str) -> str:
    """`text` as sent, once it is shown to come back whole through a `Restorer`."""
    redaction = Redaction()
    sent = redaction.redact(text)
    restorer = redaction.restorer(Audience.PANEL)
    assert restorer.feed(sent) + restorer.flush() == text
    return untagged(sent)


def test_a_phone_number_said_over_two_lines_is_replaced_on_both() -> None:
    first, second = _SPOKEN_PHONE

    sent = _sent_and_back(f"Ravi: my number is {first}\n{second} for the pilot")

    assert sent == "Ravi: my number is <PHONE_1>\n<PHONE_2> for the pilot"


def test_an_email_spelt_over_two_lines_is_replaced_on_both() -> None:
    sent = _sent_and_back("Please write to rahul\nat gmail dot com today")

    assert sent == "Please write to <EMAIL_1>\n<EMAIL_2> today"


def test_a_number_finished_on_a_line_added_later_is_replaced_on_both() -> None:
    """The first line alone says too few digits to be a number, and was read and remembered."""
    first = "Meera: the other one is eight seven six five four"
    assert _sent_and_back(first) == first

    sent = _sent_and_back(f"{first}\nthree two one zero nine, okay")

    assert sent == "Meera: the other one is <PHONE_1>\n<PHONE_2>, okay"


def test_a_number_begun_on_a_remembered_line_is_replaced_on_the_new_one() -> None:
    first = "Kiran: reach me on seven seven eight eight nine nine"
    second = "double one double two, thanks"
    _sent_and_back(first)

    sent = _sent_and_back(f"{first}\n{second}")

    assert sent == "Kiran: reach me on <PHONE_1>\n<PHONE_2>, thanks"
    assert _sent_and_back(f"{first}\n{second}") == sent
