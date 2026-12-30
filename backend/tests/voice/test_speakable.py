from collections.abc import AsyncIterator

import pytest

from app.voice.speakable import Sentences, speakable, spoken_sentences


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("**Delivery** is on the fifth.", "Delivery is on the fifth."),
        ("- Enterprise is forty lakh.", "Enterprise is forty lakh."),
        ("## Pricing", "Pricing"),
        ("See https://example.com/pricing for more.", "See for more."),
        ("Forty lakh [P1].", "Forty lakh."),
        ("@CoCall what is the price?", "what is the price?"),
        ("Hey CoCall, what is the price?", "what is the price?"),
        ("CoCall, tell me more.", "tell me more."),
        ("हे कोकॉल, कीमत क्या है?", "कीमत क्या है?"),
        ("I'm CoCall, here to help.", "I'm CoCall, here to help."),
        ("[P2]", ""),
        ("`code` stays", "code stays"),
    ],
)
def test_what_reads_badly_aloud_or_could_invoke_the_agent_is_dropped(
    written: str, said: str
) -> None:
    assert speakable(written) == said


def test_sentences_are_cut_as_they_are_written_but_not_at_abbreviations_or_decimals() -> None:
    sentences = Sentences()

    assert sentences.feed("Price is Rs. 4") == []
    assert sentences.feed("0 lakh, i.e. 3.5 crore over") == []
    assert sentences.feed(" time. Mr. A. Kumar agreed! दिल्ली में") == [
        "Price is Rs. 40 lakh, i.e. 3.5 crore over time.",
        "Mr. A. Kumar agreed!",
    ]
    assert sentences.feed(" डिलीवरी होगी। Then") == ["दिल्ली में डिलीवरी होगी।"]
    assert sentences.rest() == "Then"


async def streamed(*deltas: str) -> AsyncIterator[str]:
    for delta in deltas:
        yield delta


async def collect(text: AsyncIterator[str], max_chars: int = 400) -> list[str]:
    return [s async for s in spoken_sentences(text, max_chars)]


async def test_each_sentence_comes_out_whole_and_the_unended_last_one_too() -> None:
    assert await collect(
        streamed("Deli", "very is on the ", "fifth. Pay", "ment on ", "receipt")
    ) == [
        "Delivery is on the fifth.",
        "Payment on receipt",
    ]


async def test_an_answer_stops_at_the_last_sentence_that_fits() -> None:
    text = streamed("One two three. ", "Four five six. ", "Seven eight nine.")

    assert await collect(text, max_chars=30) == ["One two three.", "Four five six."]


async def test_a_first_sentence_too_long_is_cut_at_a_word() -> None:
    assert await collect(streamed("Alpha beta gamma delta epsilon."), max_chars=18) == [
        "Alpha beta gamma"
    ]


async def test_reading_stops_once_the_answer_is_long_enough() -> None:
    closed: list[bool] = []

    async def endless() -> AsyncIterator[str]:
        try:
            while True:
                yield "More words here. "
        finally:
            closed.append(True)

    assert len(await collect(endless(), max_chars=40)) == 2
    assert closed == [True]
