import logging
from collections.abc import Callable

import pytest
from pydantic import BaseModel

from app.export import ExportEntry, TranscriptExport, prepare_export
from app.llm import Model, ModelError
from app.transcript.model import Script, Transcript
from tests.export.conftest import ASHA, BEN, DETAILS, EXPORTED_AT, options, said, transcript
from tests.export.fake_model import FakeCleaningModel, drop_fillers


async def export(
    stored: Transcript,
    model: Model | None = None,
    scripts: tuple[Script, ...] = (Script.NATIVE,),
    translation: bool = False,
) -> TranscriptExport:
    return await prepare_export(
        stored,
        DETAILS,
        options(*scripts, translation=translation),
        model or FakeCleaningModel(),
        exported_at=EXPORTED_AT,
    )


def native(entry: ExportEntry) -> str:
    return entry.texts[Script.NATIVE]


async def test_each_utterance_is_cleaned_and_keeps_its_speaker_and_time() -> None:
    stored = transcript(
        said(ASHA, 0, "Um haan, pricing pe baat karte hain."),
        said(BEN, 65, "Uh okay, and the annual plan?"),
    )

    exported = await export(stored)

    assert [(e.speaker, e.started_at, native(e)) for e in exported.entries] == [
        ("Asha Rao", stored.utterances[0].started_at, "haan, pricing pe baat karte hain."),
        ("Ben Cole", stored.utterances[1].started_at, "okay, and the annual plan?"),
    ]
    assert stored.utterances[0].text == "Um haan, pricing pe baat karte hain."


async def test_each_chosen_script_is_cleaned() -> None:
    stored = transcript(said(ASHA, 0, "उम, ये टेस्टिंग है", code_mixed="Um, ye testing hai"))

    code_mixed = await export(stored, scripts=(Script.CODE_MIXED,))
    both = await export(stored, scripts=(Script.NATIVE, Script.CODE_MIXED))

    assert code_mixed.entries[0].texts == {Script.CODE_MIXED: "ye testing hai"}
    assert both.entries[0].texts == {
        Script.NATIVE: "उम, ये टेस्टिंग है",
        Script.CODE_MIXED: "ye testing hai",
    }


async def test_a_changed_number_in_one_script_keeps_only_that_script_as_spoken() -> None:
    stored = transcript(said(ASHA, 0, "उम बजट २० लाख", code_mixed="Um budget 20 lakh"))

    def misquote_latin(text: str) -> str:
        return drop_fillers(text).replace("20", "25")

    exported = await export(
        stored, FakeCleaningModel(misquote_latin), scripts=(Script.NATIVE, Script.CODE_MIXED)
    )

    assert exported.entries[0].texts == {
        Script.NATIVE: "उम बजट २० लाख",
        Script.CODE_MIXED: "Um budget 20 lakh",
    }


async def test_languages_heard_are_listed_once_in_order() -> None:
    stored = transcript(
        said(ASHA, 0, "Hello", "en-IN"),
        said(BEN, 1, "नमस्ते", "hi-IN"),
        said(ASHA, 2, "Okay", "en-IN"),
    )

    assert (await export(stored)).languages == ("en-IN", "hi-IN")


async def test_an_utterance_whose_numbers_the_model_changed_stays_as_spoken(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = transcript(said(ASHA, 0, "Um per seat 1,200 rupees, 18% GST alag se."))

    def misquote(text: str) -> str:
        return drop_fillers(text).replace("1,200", "1,500")

    with caplog.at_level(logging.WARNING):
        exported = await export(stored, FakeCleaningModel(misquote))

    assert native(exported.entries[0]) == "Um per seat 1,200 rupees, 18% GST alag se."
    assert "numbers" in caplog.text


@pytest.mark.parametrize(
    ("spoken", "cleaned"),
    [
        ("Um total 1,50,000 rupees for 2.5 months.", "total 150000 rupees for 2.5 months."),
        ("Um 20, 20 lakh ka budget.", "20 lakh ka budget."),
        ("उम बजट २० लाख है।", "बजट २० लाख है।"),
    ],
)
async def test_regrouped_or_repeated_numbers_count_as_unchanged(spoken: str, cleaned: str) -> None:
    exported = await export(transcript(said(ASHA, 0, spoken)), FakeCleaningModel(lambda _: cleaned))

    assert native(exported.entries[0]) == cleaned


@pytest.mark.parametrize(
    ("spoken", "changed"),
    [
        ("बजट २० लाख है।", "बजट २५ लाख है।"),
        ("Uh revenue 3 billion.", "revenue 3.5 billion."),
        ("Meeting on 20.11.2026.", "Meeting on 21.11.2026."),
    ],
)
async def test_a_changed_number_in_any_script_keeps_the_words_as_spoken(
    spoken: str, changed: str
) -> None:
    exported = await export(transcript(said(ASHA, 0, spoken)), FakeCleaningModel(lambda _: changed))

    assert native(exported.entries[0]) == spoken


async def test_each_utterance_gets_an_english_translation_when_asked() -> None:
    stored = transcript(said(ASHA, 0, "Um per seat 1,200 rupees hai."))
    model = FakeCleaningModel(translate=lambda _: "It is 1,200 rupees per seat.")

    exported = await export(stored, model, translation=True)

    assert exported.entries[0].translation == "It is 1,200 rupees per seat."


async def test_a_translation_with_changed_numbers_is_left_out(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = transcript(said(ASHA, 0, "Per seat 1,200 rupees hai."))
    model = FakeCleaningModel(translate=lambda _: "It is 1,500 rupees per seat.")

    with caplog.at_level(logging.WARNING):
        exported = await export(stored, model, translation=True)

    assert exported.entries[0].translation is None
    assert native(exported.entries[0]) == "Per seat 1,200 rupees hai."
    assert "translating" in caplog.text


async def test_an_utterance_the_model_skipped_stays_as_spoken() -> None:
    class SkippingSecond(FakeCleaningModel):
        async def answer[T: BaseModel](
            self,
            *,
            task: str,
            system: str,
            prompt: str,
            schema: type[T],
            max_output_tokens: int,
            context: str | None = None,
        ) -> T:
            full = await super().answer(
                task=task,
                system=system,
                prompt=prompt,
                schema=schema,
                max_output_tokens=max_output_tokens,
            )
            data = full.model_dump()
            data["entries"] = [entry for entry in data["entries"] if entry["index"] != 1]
            return schema.model_validate(data)

    stored = transcript(said(ASHA, 0, "Um haan."), said(BEN, 3, "Uh okay."))

    exported = await export(stored, SkippingSecond())

    assert [native(entry) for entry in exported.entries] == ["haan.", "Uh okay."]


async def test_a_long_transcript_is_cleaned_in_several_requests_in_order() -> None:
    stored = transcript(
        *(
            said(ASHA if i % 2 == 0 else BEN, i * 10, f"Um point {i}: " + "aage badhte hain " * 10)
            for i in range(600)
        )
    )
    model = FakeCleaningModel()

    exported = await export(stored, model)

    assert len(model.prompts) > 1
    assert max(len(prompt) for prompt in model.prompts) < 20_000
    assert [native(e).split(":")[0] for e in exported.entries] == [f"point {i}" for i in range(600)]


async def test_a_meeting_where_nothing_was_said_needs_no_model() -> None:
    model = FakeCleaningModel()

    exported = await export(transcript(), model)

    assert exported.entries == ()
    assert model.prompts == []


async def test_an_utterance_the_model_rewrote_stays_as_spoken(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = transcript(said(ASHA, 0, "Um we agreed on the price."))

    with caplog.at_level(logging.WARNING):
        exported = await export(stored, FakeCleaningModel(lambda _: "We have not agreed."))

    assert native(exported.entries[0]) == "Um we agreed on the price."
    assert "rewrote" in caplog.text
    assert "Asha" not in caplog.text


class FlakyModel(FakeCleaningModel):
    """Fails a request whose prompt `fails` picks out."""

    def __init__(self, fails: Callable[[str], bool]) -> None:
        super().__init__()
        self.fails = fails
        self.asked = 0

    async def answer[T: BaseModel](
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: type[T],
        max_output_tokens: int,
        context: str | None = None,
    ) -> T:
        self.asked += 1
        if self.fails(prompt):
            raise ModelError("OpenRouter request failed: timed out")
        return await super().answer(
            task=task,
            system=system,
            prompt=prompt,
            schema=schema,
            max_output_tokens=max_output_tokens,
        )


def long_call(lines: int = 100) -> Transcript:
    return transcript(
        *(said(ASHA, i, f"Um point {i}. " + "aage badhte hain " * 10) for i in range(lines))
    )


async def test_a_request_too_long_for_the_model_is_tried_again_in_halves() -> None:
    model = FlakyModel(lambda prompt: len(prompt) > 2_500)

    exported = await export(long_call(30), model)

    assert exported.uncleaned == 0
    assert all(native(entry).startswith("point") for entry in exported.entries)


async def test_utterances_the_model_keeps_failing_on_stay_as_spoken_and_are_counted() -> None:
    exported = await export(long_call(), FlakyModel(lambda prompt: "point 50." in prompt))

    spoken = [entry for entry in exported.entries if entry.uncleaned]
    assert 0 < exported.uncleaned == len(spoken) < 50
    assert all(native(entry).startswith("Um point") for entry in spoken)
    assert native(exported.entries[0]).startswith("point 0.")
    assert len(exported.entries) == 100


async def test_an_export_gives_up_soon_when_the_model_is_down() -> None:
    model = FlakyModel(lambda _prompt: True)

    with pytest.raises(ModelError):
        await export(long_call(2_000), model)

    assert model.asked < 20
