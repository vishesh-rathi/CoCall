"""The only language-model adapter: any service that speaks OpenAI's chat completions. What sets
one service apart from another is its `LlmProvider` (ADR 0025)."""

import asyncio
import json
from asyncio import CancelledError
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, Self

import httpx2
from langfuse import Langfuse
from openai import (
    APIError,
    AsyncOpenAI,
    ContentFilterFinishReasonError,
    DefaultAsyncHttpx2Client,
    LengthFinishReasonError,
)
from openai.types import CompletionUsage
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionMessageParam,
    ParsedChatCompletion,
)
from pydantic import BaseModel, ValidationError

from app.core.config import ReasoningEffort, Settings, StructuredOutput
from app.core.connections import KEEP_CONNECTIONS_S
from app.core.logs import shape_of
from app.llm.model import ModelError
from app.llm.providers import LlmProvider, llm_provider
from app.llm.tracing import Generation

TIMEOUT_S = 60.0
"""One answer, end to end, retries and all; a slower provider counts as failed. For a stream, the
longest silence."""
_CONNECTIONS = httpx2.Limits(
    max_connections=1000, max_keepalive_connections=100, keepalive_expiry=KEEP_CONNECTIONS_S
)
_MAX_RETRIES = 2
"""The SDK's retries of connection errors, 408, 429 and 5xx, with backoff."""


class OpenAICompatibleModel:
    """Sends no sampling knobs (temperature etc.): newer models reject them."""

    def __init__(
        self,
        client: AsyncOpenAI | None,
        provider: LlmProvider,
        model_id: str,
        langfuse: Langfuse | None = None,
        timeout_s: float = TIMEOUT_S,
        effort: ReasoningEffort | None = None,
        structured_output: StructuredOutput = "json_schema",
    ) -> None:
        """`client` is None when no key is configured; every answer then fails loudly. With
        `langfuse`, each request is traced (ADR 0023). `effort` is how hard the model reasons
        first; None or empty leaves it to the model's default. `structured_output` is how it is
        held to a schema: by the provider, or, for a model that can't be, by asking and checking."""
        self._client = client
        self._provider = provider
        self._model_id = model_id
        self._langfuse = langfuse
        self._timeout_s = timeout_s
        self._structured_output = structured_output
        self._extra_body = {**provider.body, **(provider.reasoning(effort) if effort else {})}

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        model_id: str | None = None,
        http_client: httpx2.AsyncClient | None = None,
        timeout_s: float = TIMEOUT_S,
        langfuse: Langfuse | None = None,
        effort: ReasoningEffort | None = None,
    ) -> Self:
        """`model_id` defaults to the frontier model, `LLM_MODEL`; `timeout_s` bounds each request,
        longer only for long writing such as Artifacts."""
        model_id = model_id or settings.llm_model
        provider = llm_provider(settings)
        mode = settings.llm_structured_output
        key = provider.key.get_secret_value()
        if not key:
            return cls(None, provider, model_id, langfuse, timeout_s, effort, mode)
        # Key and base URL are explicit, so ambient OPENAI_* variables are never used.
        client = AsyncOpenAI(
            api_key=key,
            base_url=provider.base_url,
            http_client=http_client or DefaultAsyncHttpx2Client(limits=_CONNECTIONS),
            timeout=timeout_s,
            max_retries=_MAX_RETRIES,
        )
        # The SDK imports this on first use, which would stall the event loop mid-call.
        _ = client.chat.completions
        return cls(client, provider, model_id, langfuse, timeout_s, effort, mode)

    async def answer[T: BaseModel](
        self, *, task: str, system: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> T:
        if self._client is None:
            raise ModelError(f"{self._provider.key_name} is not set")
        if self._structured_output == "json_object":
            system = f"{system}\n\n{_asking_for(schema)}"
        generation = Generation(
            self._langfuse,
            task=task,
            model_id=self._model_id,
            input=_messages(system, prompt),
            model_parameters={"max_tokens": max_output_tokens},
            metadata={"schema": schema.__name__},
        )
        try:
            completion, answer = await self._answered(
                self._client, system, prompt, schema, max_output_tokens
            )
        except BaseException as error:
            generation.failed(error)
            raise
        generation.answered(
            answer.model_dump(mode="json"),
            completion.usage,
            _reasoning(completion.choices[0].message),
        )
        return answer

    async def _answered[T: BaseModel](
        self,
        client: AsyncOpenAI,
        system: str,
        prompt: str,
        schema: type[T],
        max_output_tokens: int,
    ) -> tuple[ChatCompletion, T]:
        try:
            async with asyncio.timeout(self._timeout_s):
                if self._structured_output == "json_object":
                    written = await client.chat.completions.create(
                        model=self._model_id,
                        messages=_messages(system, prompt),
                        response_format={"type": "json_object"},
                        max_tokens=max_output_tokens,
                        extra_body=self._extra_body,
                    )
                    return written, schema.model_validate_json(_content(written))
                parsed = await client.chat.completions.parse(
                    model=self._model_id,
                    messages=_messages(system, prompt),
                    response_format=schema,
                    max_tokens=max_output_tokens,
                    extra_body=self._extra_body,
                )
                return parsed, _parsed(parsed)
        except TimeoutError as error:
            raise ModelError(f"{self._provider.label} took over {self._timeout_s:.0f}s") from error
        except LengthFinishReasonError as error:
            raise ModelError(f"The answer was cut off at {max_output_tokens} tokens") from error
        except ContentFilterFinishReasonError as error:
            raise ModelError("The provider's content filter stopped the answer") from error
        except ValidationError as error:
            raise ModelError(
                f"The answer did not match {schema.__name__}: {shape_of(error)}"
            ) from None
        except (AttributeError, TypeError) as error:
            # A provider can answer 200 with an error, or no JSON at all; the SDK trips over it.
            raise ModelError(f"{self._provider.label} sent no completion") from error
        except APIError as error:
            raise ModelError(f"{self._provider.label} request failed: {error}") from error

    async def stream(
        self, *, task: str, system: str, prompt: str, max_output_tokens: int
    ) -> AsyncGenerator[str]:
        """Plain text, yielded as the model writes it (`StreamingModel`)."""
        if self._client is None:
            raise ModelError(f"{self._provider.key_name} is not set")
        generation = Generation(
            self._langfuse,
            task=task,
            model_id=self._model_id,
            input=_messages(system, prompt),
            model_parameters={"max_tokens": max_output_tokens},
        )
        written: list[str] = []
        usage: CompletionUsage | None = None
        try:
            async with aclosing(
                self._chunks(self._client, system, prompt, max_output_tokens)
            ) as chunks:
                async for chunk in chunks:
                    usage = chunk.usage or usage
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    if choice.delta.content:
                        generation.first_output()
                        written.append(choice.delta.content)
                        yield choice.delta.content
                    _refuse_cut_off(choice.finish_reason, max_output_tokens)
        except (GeneratorExit, CancelledError):
            # Stopped early, as when a person speaks over the Agent: what was said so far.
            generation.answered("".join(written), usage, {"stopped_early": True})
            raise
        except BaseException as error:
            generation.failed(error)
            raise
        generation.answered("".join(written), usage)

    async def _chunks(
        self, client: AsyncOpenAI, system: str, prompt: str, max_output_tokens: int
    ) -> AsyncGenerator[ChatCompletionChunk]:
        try:
            chunks = await client.chat.completions.create(
                model=self._model_id,
                messages=_messages(system, prompt),
                max_tokens=max_output_tokens,
                stream=True,
                extra_body={**self._extra_body, **self._provider.stream_body},
            )
            async with chunks:
                async for chunk in chunks:
                    yield chunk
        except APIError as error:
            raise ModelError(f"{self._provider.label} request failed: {error}") from error
        except httpx2.HTTPError as error:
            # Mid-stream, a dropped connection surfaces from the transport, not as APIError.
            raise ModelError(f"{self._provider.label} stream broke off: {error!r}") from error


def _refuse_cut_off(finish_reason: str | None, max_output_tokens: int) -> None:
    if finish_reason == "length":
        raise ModelError(f"The answer was cut off at {max_output_tokens} tokens")
    if finish_reason == "content_filter":
        raise ModelError("The provider's content filter stopped the answer")


def _messages(system: str, prompt: str) -> list[ChatCompletionMessageParam]:
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]


def _asking_for(schema: type[BaseModel]) -> str:
    """The schema in words, for a model whose provider can't enforce it."""
    return (
        "Answer with one JSON object and nothing else, valid against this JSON schema:\n"
        f"{json.dumps(schema.model_json_schema(), ensure_ascii=False)}"
    )


def _content(completion: ChatCompletion) -> str:
    """The text of a whole answer; as `parse` does, one cut off or filtered is an error."""
    if not completion.choices:
        raise ModelError("The model returned no answer")
    choice = completion.choices[0]
    if choice.finish_reason == "length":
        raise LengthFinishReasonError(completion=completion)
    if choice.finish_reason == "content_filter":
        raise ContentFilterFinishReasonError
    if choice.message.refusal:
        # Not the refusal's words: they may quote what it was given.
        raise ModelError(f"The model refused ({len(choice.message.refusal)} characters)")
    if not choice.message.content:
        raise ModelError("The model returned no answer")
    return choice.message.content


def _parsed[T: BaseModel](completion: ParsedChatCompletion[T]) -> T:
    if not completion.choices:
        raise ModelError("The model returned no answer")
    message = completion.choices[0].message
    if message.refusal:
        # Not the refusal's words: they may quote what it was given.
        raise ModelError(f"The model refused ({len(message.refusal)} characters)")
    if message.parsed is None:
        raise ModelError("The model returned no answer")
    return message.parsed


def _reasoning(message: BaseModel) -> dict[str, object] | None:
    """The model's thinking, when the provider returns it, for the trace."""
    extra: dict[str, Any] = message.model_extra or {}
    reasoning = extra.get("reasoning") or extra.get("reasoning_content")
    return {"reasoning": reasoning} if isinstance(reasoning, str) and reasoning else None
