"""Sarvam text language identification: which language a text is in, Latin letters or not.

API: https://docs.sarvam.ai/api-reference-docs/text/identify-language
"""

import asyncio
from typing import Self

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.sarvam.connection import SarvamError
from app.speech.recognition import RecognitionError
from app.transcript.model import language_tag

SARVAM_LANGUAGE_ID_URL = "https://api.sarvam.ai/text-lid"
MAX_INPUT_CHARS = 1_000
"""Sarvam refuses longer inputs."""
_TIMEOUT_S = 1.5
"""Someone may be waiting for an answer; it usually takes about half a second."""


class SarvamLanguageIdError(SarvamError, RecognitionError):
    pass


class _Answer(BaseModel):
    language_code: str | None = None


class SarvamLanguageId:
    def __init__(
        self, client: httpx.AsyncClient, url: str, api_key: str, timeout_s: float = _TIMEOUT_S
    ) -> None:
        self._client = client
        self._url = url
        self._api_key = api_key
        self._timeout_s = timeout_s

    @classmethod
    def from_settings(cls, client: httpx.AsyncClient, settings: Settings) -> Self:
        return cls(client, SARVAM_LANGUAGE_ID_URL, settings.sarvam_api_key.get_secret_value())

    async def language_of(self, text: str) -> str | None:
        """The language tag (`gu-IN`) of `text`, romanised or not; None if Sarvam can't tell.
        Raises SarvamLanguageIdError."""
        try:
            async with asyncio.timeout(self._timeout_s):
                response = await self._client.post(
                    self._url,
                    json={"input": text[:MAX_INPUT_CHARS]},
                    headers={"api-subscription-key": self._api_key},
                    timeout=self._timeout_s,
                )
            response.raise_for_status()
            return language_tag(_Answer.model_validate_json(response.content).language_code)
        except (httpx.HTTPError, TimeoutError, ValidationError) as error:
            raise SarvamLanguageIdError(
                f"Sarvam language identification failed: {error!r}"
            ) from error
