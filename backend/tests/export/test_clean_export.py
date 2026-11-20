import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from cocall.export import UnusableCleaningError, clean_export, to_markdown
from cocall.llm import TruncatedOutputError
from cocall.transcript.model import Participant, Transcript, Utterance
from tests.export.fake_model import FakeCleaningModel, drop_fillers, turns_in

MEETING = uuid4()
START = datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC)
ASHA = Participant("p1", "Asha Rao")
BEN = Participant("p2", "Ben Cole")


def said(who: Participant, at_s: float, text: str, language: str = "hi-IN") -> Utterance:
    at = START + timedelta(seconds=at_s)
    return Utterance(MEETING, who, at, at + timedelta(seconds=2), text, language)


def transcript(*utterances: Utterance) -> Transcript:
    return Transcript(MEETING, utterances)


async def test_consecutive_utterances_by_one_speaker_become_one_clean_turn() -> None:
    stored = transcript(
        said(ASHA, 0, "Um haan, pricing pe baat karte hain."),
        said(ASHA, 3, "Matlab per seat 1,200 rupees hai."),
        said(BEN, 65, "Uh okay, and the annual plan?"),
        said(ASHA, 3725, "Annual pe 10% off."),
    )

    export = await clean_export(stored, FakeCleaningModel(), include_translation=False)

    assert to_markdown(export) == (
        "# Clean Export\n"
        "\n"
        "Meeting started 2026-11-20 10:00 UTC\n"
        "\n"
        "## Asha Rao · 00:00:00\n"
        "\n"
        "haan, pricing pe baat karte hain. per seat 1,200 rupees hai.\n"
        "\n"
        "## Ben Cole · 00:01:05\n"
        "\n"
        "okay, and the annual plan?\n"
        "\n"
        "## Asha Rao · 01:02:05\n"
        "\n"
        "Annual pe 10% off.\n"
    )
    assert stored.utterances[0].text == "Um haan, pricing pe baat karte hain."


async def test_a_turn_whose_numbers_the_model_changed_keeps_its_words_as_spoken(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = transcript(
        said(ASHA, 0, "Um per seat 1,200 rupees, 18% GST alag se."),
        said(BEN, 5, "Uh so 2 years, 40 seats?"),
    )

    def misquote(text: str) -> str:
        return drop_fillers(text).replace("1,200", "1,500")

    with caplog.at_level(logging.WARNING):
        export = await clean_export(stored, FakeCleaningModel(misquote), include_translation=False)

    assert [turn.text for turn in export.turns] == [
        "Um per seat 1,200 rupees, 18% GST alag se.",
        "so 2 years, 40 seats?",
    ]
    assert "numbers" in caplog.text


async def test_numbers_written_differently_but_equal_still_count_as_unchanged() -> None:
    stored = transcript(said(ASHA, 0, "Um total 1,50,000 rupees for 2.5 months."))

    def regroup(text: str) -> str:
        return drop_fillers(text).replace("1,50,000", "150000")

    export = await clean_export(stored, FakeCleaningModel(regroup), include_translation=False)

    assert export.turns[0].text == "total 150000 rupees for 2.5 months."


@pytest.mark.parametrize(
    ("spoken", "changed"),
    [
        ("Um budget 20 lakh hai.", "budget 20 crore hai."),
        ("Uh around 5 hazaar log.", "around 5 lakh log."),
        ("Um growth was 12 percent.", "growth was 12 million."),
        ("Uh revenue 3 billion.", "revenue 3."),
    ],
)
async def test_a_turn_whose_scale_the_model_changed_keeps_its_words_as_spoken(
    spoken: str, changed: str
) -> None:
    stored = transcript(said(ASHA, 0, spoken))

    export = await clean_export(
        stored, FakeCleaningModel(lambda _text: changed), include_translation=False
    )

    assert export.turns[0].text == spoken


@pytest.mark.parametrize(
    ("spoken", "cleaned"),
    [
        ("Um 20, 20 lakh ka budget.", "20 lakh ka budget."),
        ("Uh 18% GST.", "18 percent GST."),
        ("Um 2 hazaar seats.", "2 hazar seats."),
    ],
)
async def test_a_dropped_false_start_or_respelled_scale_counts_as_unchanged(
    spoken: str, cleaned: str
) -> None:
    stored = transcript(said(ASHA, 0, spoken))

    export = await clean_export(
        stored, FakeCleaningModel(lambda _text: cleaned), include_translation=False
    )

    assert export.turns[0].text == cleaned


async def test_an_english_translation_follows_each_turn_in_the_original_language() -> None:
    stored = transcript(
        said(ASHA, 0, "Um per seat 1,200 rupees hai."),
        said(BEN, 4, "Theek hai, 40 seats chahiye."),
    )
    english = {
        "per seat 1,200 rupees hai.": "It is 1,200 rupees per seat.",
        "Theek hai, 40 seats chahiye.": "Okay, we need 40 seats.",
    }
    model = FakeCleaningModel(translate=english.__getitem__)

    export = await clean_export(stored, model, include_translation=True)

    assert to_markdown(export).endswith(
        "## Asha Rao · 00:00:00\n"
        "\n"
        "per seat 1,200 rupees hai.\n"
        "\n"
        "*English:* It is 1,200 rupees per seat.\n"
        "\n"
        "## Ben Cole · 00:00:04\n"
        "\n"
        "Theek hai, 40 seats chahiye.\n"
        "\n"
        "*English:* Okay, we need 40 seats.\n"
    )


async def test_a_translation_with_changed_numbers_is_left_out(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = transcript(said(ASHA, 0, "Per seat 1,200 rupees hai."))
    model = FakeCleaningModel(translate=lambda _: "It is 1,500 rupees per seat.")

    with caplog.at_level(logging.WARNING):
        export = await clean_export(stored, model, include_translation=True)

    assert export.turns[0].translation is None
    assert export.turns[0].text == "Per seat 1,200 rupees hai."
    assert "translation" in caplog.text


class Answering:
    def __init__(self, answer: str) -> None:
        self.answer = answer

    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str:
        return self.answer


async def test_an_answer_in_a_json_code_fence_is_accepted() -> None:
    model = Answering('```json\n[{"index": 0, "text": "Pricing pe baat karte hain."}]\n```')

    export = await clean_export(
        transcript(said(ASHA, 0, "Um pricing pe baat karte hain.")),
        model,
        include_translation=False,
    )

    assert export.turns[0].text == "Pricing pe baat karte hain."


async def test_an_answer_that_is_not_the_asked_json_fails_the_export() -> None:
    model = Answering("Sure! Here is the cleaned transcript: Pricing pe baat karte hain.")

    with pytest.raises(UnusableCleaningError):
        await clean_export(
            transcript(said(ASHA, 0, "Um pricing pe baat karte hain.")),
            model,
            include_translation=False,
        )


def a_long_call(utterances: int) -> Transcript:
    """Alternating speakers, each Utterance about 200 characters with a distinct number."""
    return transcript(
        *(
            said(
                ASHA if i % 2 == 0 else BEN,
                i * 10,
                f"Um point {i}: " + "baat aage badhate hain " * 8,
            )
            for i in range(utterances)
        )
    )


async def test_a_long_transcript_is_cleaned_in_several_requests_in_order() -> None:
    model = FakeCleaningModel()

    export = await clean_export(a_long_call(600), model, include_translation=False)

    assert len(model.prompts) > 1
    assert max(len(prompt) for prompt in model.prompts) < 20_000
    assert [turn.text.split(":")[0] for turn in export.turns] == [f"point {i}" for i in range(600)]


async def test_a_long_monologue_is_split_into_several_turns_by_the_same_speaker() -> None:
    stored = transcript(*(said(ASHA, i * 10, f"Point {i}. " + "x" * 190) for i in range(100)))

    export = await clean_export(stored, FakeCleaningModel(), include_translation=False)

    assert len(export.turns) > 1
    assert {turn.speaker for turn in export.turns} == {"Asha Rao"}
    assert " ".join(turn.text for turn in export.turns) == " ".join(
        u.text for u in stored.utterances
    )


class TruncatingAboveTurns(FakeCleaningModel):
    """Cuts its answer off whenever it is asked about more than `limit` turns at once."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str:
        if len(turns_in(prompt)) > self.limit:
            raise TruncatedOutputError(max_output_tokens)
        return await super().complete(
            system=system, prompt=prompt, max_output_tokens=max_output_tokens
        )


async def test_a_request_whose_answer_is_cut_off_is_retried_in_smaller_parts() -> None:
    export = await clean_export(a_long_call(40), TruncatingAboveTurns(3), include_translation=False)

    assert [turn.text.split(":")[0] for turn in export.turns] == [f"point {i}" for i in range(40)]
