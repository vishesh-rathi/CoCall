from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.transcript.code_mixing import in_both_scripts
from app.transcript.model import Participant, Script, Utterance
from tests.fakes.transliterator import FakeTransliterator

AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def utterance(text: str, language: str | None = "hi-IN", *, by_agent: bool = False) -> Utterance:
    return Utterance(uuid4(), Participant("1", "Asha"), AT, AT, text, language, by_agent=by_agent)


NATIVE = {"testing": "टेस्टिंग", "annual plan": "एनुअल प्लान", "Priya": "प्रिया", "meeting,": "मीटिंग,"}


LATIN = {"ये testing के लिए है": "Ye testing ke liye hai", "ये testing है": "Ye testing hai"}


def transliterating(*, fails: bool = False, native_fails: bool = False) -> FakeTransliterator:
    return FakeTransliterator(LATIN, NATIVE, fails=fails, native_fails=native_fails)


async def test_an_indic_utterance_comes_in_both_scripts_from_the_text_as_heard() -> None:
    transliterator = transliterating()
    passed = await in_both_scripts(utterance("ये testing के लिए है"), transliterator)

    assert passed.text_in(Script.NATIVE) == "ये टेस्टिंग के लिए है"
    assert passed.text_in(Script.CODE_MIXED) == "Ye testing ke liye hai"
    # Code-mixed comes from the English as said, not from its Devanagari spelling.
    assert transliterator.requests == [("ये testing के लिए है", "hi-IN")]


async def test_each_run_of_english_words_is_written_in_the_native_script_and_nothing_else() -> None:
    transliterator = transliterating()
    said = "अगर आप annual plan से सहज हैं, तो ₹40 लाख Priya को दीजिए। meeting, ठीक?"

    passed = await in_both_scripts(utterance(said, by_agent=True), transliterator)

    assert passed.text == "अगर आप एनुअल प्लान से सहज हैं, तो ₹40 लाख प्रिया को दीजिए। मीटिंग, ठीक?"
    assert transliterator.native_requests == [
        ("annual plan", "hi-IN"),
        ("Priya", "hi-IN"),
        ("meeting,", "hi-IN"),
    ]


@pytest.mark.parametrize(
    ("language", "code"), [("ta-IN", "ta-IN"), ("or", "od-IN"), ("mr", "mr-IN")]
)
async def test_the_native_script_is_the_language_heard(language: str, code: str) -> None:
    transliterator = transliterating()
    await in_both_scripts(utterance("ये testing है", language), transliterator)
    assert transliterator.native_requests == [("testing", code)]


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Let's talk pricing", "hi-IN"),  # Latin throughout: English, whatever the tag
        ("ये testing है", "en-IN"),
        ("ये testing है", None),
        ("ये testing है", "fr-FR"),
        ("ये टेस्टिंग है", "hi-IN"),
    ],
)
async def test_only_english_inside_indic_speech_is_rewritten(
    text: str, language: str | None
) -> None:
    transliterator = transliterating()
    passed = await in_both_scripts(utterance(text, language), transliterator)
    assert transliterator.native_requests == []
    assert passed.text == text


async def test_hindi_heard_in_latin_letters_is_written_in_devanagari_as_its_native_text() -> None:
    transliterator = transliterating()
    said = "Kya tum Hindi mein baat kar sakte ho?"

    passed = await in_both_scripts(utterance(said), transliterator)

    assert transliterator.native_requests == [(said, "hi-IN")]
    assert passed.code_mixed_text == said


async def test_a_failed_native_rewrite_keeps_the_words_as_heard(
    caplog: pytest.LogCaptureFixture,
) -> None:
    passed = await in_both_scripts(utterance("ये testing है"), transliterating(native_fails=True))

    assert passed.text == "ये testing है"
    assert passed.code_mixed_text == "Ye testing hai"
    assert "English words left in Latin" in caplog.text


async def test_the_language_heard_is_passed_on_to_transliteration() -> None:
    transliterator = transliterating()

    await in_both_scripts(utterance("ये टेस्टिंग है"), transliterator)

    assert transliterator.requests == [("ये टेस्टिंग है", "hi-IN")]


async def test_an_utterance_already_in_latin_script_is_not_sent_to_be_transliterated() -> None:
    transliterator = transliterating()

    passed = await in_both_scripts(utterance("Pricing pe baat karte hain"), transliterator)

    assert transliterator.requests == []
    assert passed.code_mixed_text == "Pricing pe baat karte hain"


async def test_a_failed_transliteration_keeps_the_utterance_in_its_native_script(
    caplog: pytest.LogCaptureFixture,
) -> None:
    passed = await in_both_scripts(utterance("नमस्ते"), transliterating(fails=True))

    assert passed.code_mixed_text is None
    assert passed.text_in(Script.CODE_MIXED) == "नमस्ते"
    assert "Sarvam is down" in caplog.text


@pytest.mark.parametrize(
    ("text", "sent"),
    [
        ("café crème", False),
        ("12,500 rupees!", False),
        ("", False),
        ("नमस्ते OK", True),
        ("Привет", True),
    ],
)
async def test_only_text_with_a_letter_outside_latin_script_is_transliterated(
    text: str, sent: bool
) -> None:
    transliterator = transliterating()

    passed = await in_both_scripts(utterance(text), transliterator)

    assert bool(transliterator.requests) is sent
    assert passed.text == text
    if not sent:
        assert passed.code_mixed_text == text
