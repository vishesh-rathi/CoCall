"""The only Anthropic adapter."""

from typing import Self

import httpx2
from anthropic import APIError, AsyncAnthropic
from anthropic.types import TextBlock

from cocall.config import Settings
from cocall.llm.model import ModelError, TruncatedOutputError


class AnthropicModel:
    def __init__(self, client: AsyncAnthropic, model_id: str) -> None:
        self._client = client
        self._model_id = model_id

    @classmethod
    def from_settings(
        cls, settings: Settings, *, http_client: httpx2.AsyncClient | None = None
    ) -> Self:
        # Key and base URL are always explicit, so the SDK never falls back to ambient env.
        client = AsyncAnthropic(
            api_key=settings.anthropic_api_key.get_secret_value(),
            base_url=settings.anthropic_base_url,
            http_client=http_client,
        )
        return cls(client, settings.frontier_model)

    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str:
        try:
            message = await self._client.messages.create(
                model=self._model_id,
                max_tokens=max_output_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
        except APIError as error:
            raise ModelError(f"Anthropic request failed: {error}") from error
        if message.stop_reason == "max_tokens":
            raise TruncatedOutputError(max_output_tokens)
        texts = [block.text for block in message.content if isinstance(block, TextBlock)]
        if not texts:
            raise ModelError(f"The model returned no text (stop reason {message.stop_reason})")
        return "".join(texts)
