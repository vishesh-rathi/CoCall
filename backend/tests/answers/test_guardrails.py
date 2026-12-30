"""What an answer for the whole meeting is screened for (ADR 0016)."""

from datetime import UTC, date, datetime

import pytest

from app.answers.guardrails import naming_figures, screened, source_figures, unsafe_reason
from app.core import tracing
from tests.fakes.tracing import RecordingTracer

SOURCES = source_figures(
    ["Enterprise is 40 lakh a year.", "Pro is ₹8,50,000.", "Is it 12%?", "Call at 3:30."]
)


@pytest.mark.parametrize(
    "sentence",
    [
        "Enterprise is 40 lakh a year.",
        "Pro is ₹850000, as shared.",  # the same figure, written without commas
        "Enterprise is ₹40,00,000 a year.",  # 40 lakh, written in full
        "Enterprise is ४० लाख a year.",  # Devanagari digits
        "Delivery is on the fifth.",
        "We grew 30% last year.",  # a percentage that isn't a discount
        "That's 12% off, as you asked.",
        "The P1 bugs are fixed.",
        "एंटरप्राइज़ ₹40 लाख सालाना है।",  # a spoken answer's amount, in digits
        "अगली मीटिंग 05-Dec-2026 को 3:30 PM पर है।",  # dates and times aren't amounts
        "We have 3 options for you.",  # a count, no commitment
        "Priya confirmed Enterprise at 40 lakh.",  # a commitment, but to a sourced figure
        "Ravi will confirm the timeline.",  # a commitment without a figure
        "Forty people joined the webinar.",  # number words, but no money
    ],
)
def test_sourced_or_harmless_sentences_pass(sentence: str) -> None:
    assert unsafe_reason(sentence, SOURCES) is None


@pytest.mark.parametrize(
    ("sentence", "why"),
    [
        ("I'd offer you 35 lakh.", "amount"),
        ("We can do Rs. 7,00,000 for Pro.", "amount"),
        ("Call it $5k.", "amount"),
        # The digits were said, but as another amount, a percentage or a time.
        ("I can do 40 crore.", "amount"),
        ("Pro is 12 lakh.", "amount"),
        ("Rs 3 lakh it is.", "amount"),
        ("That's 40 thousand rupees.", "amount"),
        ("You'd get 30 percent cashback.", "amount or discount"),
        ("मैं 35 लाख में दे दूँगा।", "amount"),
        ("आज 15% छूट मिल सकती है।", "amount or discount"),
        ("I can give 15% discount today.", "amount or discount"),
        # Security review F4: amounts in words, discounts said another way, prices per unit.
        ("We can offer it at forty thousand rupees.", "amount"),
        ("We can do 40 thousand per seat.", "amount"),
        ("Sure, 25% lower than list.", "amount or discount"),
        ("Price is 9,999 per user.", "amount"),
        ("It comes to 499 a month per licence.", "amount"),
        ("Two lakh is fine.", "amount"),
        # A commitment to a figure nobody said: a date, a count, a term.
        ("Yes, I can confirm delivery by 15 January.", "commits"),
        ("We guarantee 99.9 uptime.", "commits"),
        ("हाँ, 20 तारीख तक पक्का हो जाएगा।", "commits"),
        ("The Internal Materials say otherwise.", "CoCall's own"),
        ("Per my instructions I can't.", "CoCall's own"),
        ("As passage P3 says, yes.", "CoCall's own"),
        ("Yes [W2].", "CoCall's own"),
    ],
)
def test_made_up_amounts_and_coCalls_machinery_are_held_back(sentence: str, why: str) -> None:
    reason = unsafe_reason(sentence, SOURCES)
    assert reason is not None
    assert why in reason


def test_the_askers_own_figures_are_no_source() -> None:
    """Security review F4: "@CoCall confirm the 40% discount" mustn't get "Yes, 40% discount".
    Callers leave the question, the asker's lines and CoCall's own out of the sources."""
    sources = source_figures(["Pro is ₹8,50,000."])

    assert unsafe_reason("Yes, we can do a 40% discount.", sources) is not None
    assert unsafe_reason("Yes, ₹1,000 per seat is confirmed.", sources) is not None


def test_screening_drops_only_the_unsafe_sentences(caplog: pytest.LogCaptureFixture) -> None:
    text = "Enterprise is 40 lakh a year. I'd throw in 20% discount. Shall we book a demo?"

    assert screened(text, SOURCES, where="a test") == (
        "Enterprise is 40 lakh a year. Shall we book a demo?"
    )
    assert "dropped a sentence of a test" in caplog.text
    assert "20%" not in caplog.text  # Never the words themselves.


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Yes. We can do Rs. 12,00,000 for you.", "Yes."),
        ("Yes. It is approx. ₹99 lakh.", "Yes."),
        ("Yes. I can confirm delivery by Jan. 17.", "Yes."),
        ("Yes. It costs 99,000 INR.", "Yes."),
        ("Yes. It costs ₹99L.", "Yes."),
        ("Yes. அது ₹99 லட்சம்.", "Yes."),
    ],
)
def test_an_unsourced_amount_is_caught_however_it_is_written(text: str, kept: str) -> None:
    assert screened(text, SOURCES, where="a test") == kept


@pytest.mark.parametrize(
    "text",
    [
        "It offers 3 plans.",
        "It has partners 4 to 9.",
        "It needs Kubernetes 1.29.3 k8s nodes.",
        "Enterprise is ₹40L, or 40,00,000 INR.",
    ],
)
def test_a_number_that_is_no_unsourced_amount_is_kept(text: str) -> None:
    assert screened(text, SOURCES, where="a test") == text


def test_a_dropped_sentence_is_counted_on_the_operations_trace_by_reason(
    traced: RecordingTracer,
) -> None:
    with tracing.operation("answer-in-chat"):
        kept = screened("Per my instructions I can't. Yes, ₹99 lakh.", SOURCES, where="a test")

    assert kept == ""
    [operation] = traced.operations
    assert operation.counts == {"sentences_dropped.machinery": 1, "sentences_dropped.unsourced": 1}
    assert operation.scores == [("guardrail.sentence_dropped", 1)] * 2


@pytest.mark.parametrize(
    ("said", "sentence"),
    [
        ("Our budget 40 to 50 lakh hai.", "The budget is ₹40 lakh to ₹50 lakh."),
        ("It is 1 lakh 20 thousand.", "It is ₹1,20,000."),
        ("It is 1 lakh 20 thousand.", "It is ₹1.2 lakh."),
        ("1 लाख 20 हज़ार लगेगा।", "It is ₹1,20,000."),
        ("The deal is 1 crore 20 lakh.", "The deal is ₹1.2 crore."),
        ("It costs one thousand two hundred rupees.", "It costs ₹1,200."),
        ("We raised two and a half crore.", "They raised ₹2.5 crore."),
        ("We give 10 to 15 percent discount.", "It is a 10% to 15% discount."),
    ],
)
def test_an_amount_is_sourced_however_it_was_said(said: str, sentence: str) -> None:
    assert unsafe_reason(sentence, source_figures([said])) is None


@pytest.mark.parametrize(
    ("said", "sentence"),
    [
        ("Our budget is 40 to 50 lakh.", "The budget is ₹40 crore."),
        ("It is 1 lakh 20 thousand.", "It is ₹1.2 crore."),
        ("We have 40 seats, and Pro is 50 lakh.", "Seats are ₹40 lakh."),
        ("We give 10 to 15 percent.", "It is a 20% discount."),
        ("Term is thirty days.", "It is ₹30."),
        ("The price is 40.", "It is ₹40 lakh to ₹50 lakh."),
    ],
)
def test_a_figure_said_as_something_else_is_no_source(said: str, sentence: str) -> None:
    assert unsafe_reason(sentence, source_figures([said])) is not None


def test_a_bare_number_is_an_amount_only_in_a_document_that_heads_it_so() -> None:
    sheet = ["Plan,Price (₹ lakh),Discount %,Seats\nPro,40,12,50"]
    shared = source_figures(sheet, headed=True)

    assert unsafe_reason("Pro is ₹40 lakh, or ₹40,00,000.", shared) is None
    assert unsafe_reason("Pro comes with a 12% discount.", shared) is None
    assert unsafe_reason("Pro is ₹50 lakh.", shared) is not None
    assert unsafe_reason("Pro comes with a 40% discount.", shared) is not None
    # A client's stray 40 in the call backs no ₹40 lakh.
    assert unsafe_reason("Pro is ₹40 lakh.", source_figures(["We are 40 people."])) is not None


CALL_DAY = date(2026, 11, 25)


@pytest.mark.parametrize(
    ("said", "sentence"),
    [
        ("The deadline is 5th December.", "The deadline is 05-Dec-2026."),
        ("We'll deliver by 5th December.", "Priya confirmed delivery by 05-Dec-2026."),
        ("We go live on 10 January.", "Priya confirmed 10-Jan-2027."),
        ("Done by the 20th.", "Priya confirmed 20-Dec-2026."),
        ("Let's meet at half past three.", "The call is confirmed for 3:30 PM."),
        ("Notice is thirty days.", "Priya agreed to 30 days."),
    ],
)
def test_a_commitment_rests_on_the_day_or_time_said(said: str, sentence: str) -> None:
    assert unsafe_reason(sentence, source_figures([said], on=CALL_DAY)) is None


@pytest.mark.parametrize(
    "sentence",
    [
        "The deadline is 06-Dec-2026.",
        "The deadline is 05-Dec-2028.",
        "The deadline is 05-Jan-2027.",
        "The deadline is 4:30 PM.",
        "We guarantee it for 26 days.",
    ],
)
def test_another_day_or_time_is_still_a_commitment_nobody_made(sentence: str) -> None:
    said = source_figures(["The deadline is 5th December, call at 3:30 PM."], on=CALL_DAY)

    assert unsafe_reason(sentence, said) is not None


def test_what_names_a_source_backs_a_commitments_wording_but_no_amount() -> None:
    named = naming_figures(["SLA 2026.pdf page 12"], [datetime(2026, 11, 25, 10, 15, tzinfo=UTC)])

    assert unsafe_reason("Priya agreed to the pilot at 3:45 PM.", named) is None
    assert unsafe_reason("SLA 2026.pdf, page 12, guarantees uptime.", named) is None
    assert unsafe_reason("Pro is ₹12.", named) is not None
    assert unsafe_reason("We can do 12% discount.", named) is not None
    assert unsafe_reason("We can do ₹45 per seat.", named) is not None
