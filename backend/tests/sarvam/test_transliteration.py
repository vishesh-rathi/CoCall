import json
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from app.sarvam.transliteration import MAX_INPUT_CHARS, SarvamTransliterator
from app.transcript.code_mixing import TransliterationError

URL = "https://sarvam.test/transliterate"


@pytest.fixture
async def transliterator() -> AsyncIterator[SarvamTransliterator]:
    async with httpx.AsyncClient() as client:
        yield SarvamTransliterator(client, URL, "sarvam-key")


class SizeEcho:
    """Answers each request with the size of its input, and remembers the sizes."""

    def __init__(self) -> None:
        self.sizes: list[int] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        size = len(json.loads(request.content)["input"])
        self.sizes.append(size)
        return httpx.Response(200, json={"transliterated_text": f"<{size}>"})


@respx.mock
@pytest.mark.parametrize(("language", "source"), [("hi-IN", "hi-IN"), (None, "auto")])
async def test_text_is_romanized_from_the_language_heard_or_one_sarvam_detects(
    transliterator: SarvamTransliterator, language: str | None, source: str
) -> None:
    route = respx.post(URL).respond(200, json={"transliterated_text": "Ye testing ke liye hai"})

    assert await transliterator.to_latin("ये टेस्टिंग के लिए है", language) == "Ye testing ke liye hai"

    request = route.calls.last.request
    assert request.headers["api-subscription-key"] == "sarvam-key"
    assert json.loads(request.content) == {
        "input": "ये टेस्टिंग के लिए है",
        "source_language_code": source,
        "target_language_code": "en-IN",
    }


@respx.mock
async def test_long_text_is_sent_in_pieces_cut_at_spaces(
    transliterator: SarvamTransliterator,
) -> None:
    echo = SizeEcho()
    respx.post(URL).mock(side_effect=echo)
    word = "शब्द"

    words = [word] * (MAX_INPUT_CHARS // len(word))
    result = await transliterator.to_latin(" ".join(words), "hi-IN")

    assert len(echo.sizes) == 2
    assert all(size <= MAX_INPUT_CHARS for size in echo.sizes)
    assert result == " ".join(f"<{size}>" for size in echo.sizes)


@respx.mock
@pytest.mark.parametrize(
    "response",
    [httpx.Response(429), httpx.Response(200, json={"unexpected": True})],
)
async def test_a_refusal_or_unexpected_answer_is_a_transliteration_error(
    transliterator: SarvamTransliterator, response: httpx.Response
) -> None:
    respx.post(URL).mock(return_value=response)

    with pytest.raises(TransliterationError):
        await transliterator.to_latin("नमस्ते", "hi-IN")


@respx.mock
async def test_english_words_are_written_in_the_script_of_the_language_said_in(
    transliterator: SarvamTransliterator,
) -> None:
    route = respx.post(URL).respond(200, json={"transliterated_text": "एनुअल प्लान"})

    assert await transliterator.to_native("annual plan", "hi-IN") == "एनुअल प्लान"

    assert json.loads(route.calls.last.request.content) == {
        "input": "annual plan",
        "source_language_code": "hi-IN",
        "target_language_code": "hi-IN",
    }
