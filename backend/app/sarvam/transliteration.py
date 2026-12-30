"""Sarvam transliteration: an Utterance's text rewritten in Latin script, or the Latin words in
it rewritten in its language's own script.

API: https://docs.sarvam.ai/api-reference-docs/text/transliterate
"""

import asyncio
from typing import Self

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.transcript.code_mixing import TransliterationError

SARVAM_TRANSLITERATE_URL = "https://api.sarvam.ai/transliterate"
MAX_INPUT_CHARS = 1_000
"""Sarvam refuses longer inputs (HTTP 400)."""
_TIMEOUT_S = 3.0


class _Answer(BaseModel):
    transliterated_text: str


class SarvamTransliterator:
    """Rewrites mixed Indic and English text in Latin script, the way Hinglish is typed, and
    English words said in an Indic language in that language's script."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        api_key: str,
        timeout_s: float = _TIMEOUT_S,
    ) -> None:
        """`timeout_s` bounds the whole rewrite: Utterances wait for it before they are stored,
        so a slow answer costs the code-mixed text, not the live Transcript."""
        self._client = client
        self._url = url
        self._api_key = api_key
        self._timeout_s = timeout_s

    @classmethod
    def from_settings(cls, client: httpx.AsyncClient, settings: Settings) -> Self:
        return cls(
            client,
            SARVAM_TRANSLITERATE_URL,
            settings.sarvam_api_key.get_secret_value(),
        )

    async def to_latin(self, text: str, language: str | None) -> str:
        # Sarvam's own detection fails on short or mixed text, so the language heard is passed.
        return await self._rewritten(text, language or "auto", "en-IN")

    async def to_native(self, text: str, language: str) -> str:
        # Source and target both the language: Sarvam then writes the Latin words in its script
        # as they are said ("meeting" as "मीटिंग") and leaves the rest as it is.
        return await self._rewritten(text, language, language)

    async def _rewritten(self, text: str, source: str, target: str) -> str:
        try:
            async with asyncio.timeout(self._timeout_s):
                pieces = await asyncio.gather(
                    *(self._request(piece, source, target) for piece in _pieces(text))
                )
        except TimeoutError as error:
            raise TransliterationError(
                f"Sarvam transliteration took over {self._timeout_s}s"
            ) from error
        return " ".join(pieces)

    async def _request(self, text: str, source: str, target: str) -> str:
        body = {"input": text, "source_language_code": source, "target_language_code": target}
        try:
            response = await self._client.post(
                self._url,
                json=body,
                headers={"api-subscription-key": self._api_key},
                timeout=self._timeout_s,
            )
            response.raise_for_status()
            return _Answer.model_validate_json(response.content).transliterated_text
        except (httpx.HTTPError, ValidationError) as error:
            raise TransliterationError(f"Sarvam transliteration failed: {error}") from error


def _pieces(text: str) -> list[str]:
    """`text` cut at spaces into pieces Sarvam accepts."""
    pieces: list[str] = []
    for word in text.split():
        if pieces and len(pieces[-1]) + 1 + len(word) <= MAX_INPUT_CHARS:
            pieces[-1] = f"{pieces[-1]} {word}"
        else:
            pieces.append(word)
    return pieces
