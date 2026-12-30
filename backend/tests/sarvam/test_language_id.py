import json

import httpx
import pytest
import respx

from app.sarvam.connection import SarvamError
from app.sarvam.language_id import MAX_INPUT_CHARS, SarvamLanguageId

URL = "https://sarvam.test/text-lid"


async def language_of(text: str) -> str | None:
    async with httpx.AsyncClient() as client:
        return await SarvamLanguageId(client, URL, "sarvam-key").language_of(text)


@respx.mock
async def test_the_language_of_romanised_text_is_told() -> None:
    route = respx.post(URL).respond(200, json={"language_code": "gu-IN", "script_code": "Latn"})

    assert await language_of("tu gujarati ma vaat kari shake chhe") == "gu-IN"

    request = route.calls.last.request
    assert request.headers["api-subscription-key"] == "sarvam-key"
    assert json.loads(request.content) == {"input": "tu gujarati ma vaat kari shake chhe"}


@respx.mock
async def test_a_long_text_is_told_from_its_beginning() -> None:
    route = respx.post(URL).respond(200, json={"language_code": "hi-IN"})

    await language_of("a" * (MAX_INPUT_CHARS + 1))

    assert len(json.loads(route.calls.last.request.content)["input"]) == MAX_INPUT_CHARS


@respx.mock
async def test_a_language_sarvam_cant_tell_is_none() -> None:
    respx.post(URL).respond(200, json={"language_code": None})
    assert await language_of("hmm") is None


@respx.mock
@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, text="oops"), httpx.ConnectError("down")],
)
async def test_a_failure_is_a_sarvam_error(response: httpx.Response | Exception) -> None:
    respx.post(URL).mock(side_effect=[response])
    with pytest.raises(SarvamError):
        await language_of("hello there")
