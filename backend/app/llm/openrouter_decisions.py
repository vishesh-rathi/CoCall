"""Decision models through OpenRouter's decisions endpoint, which no other provider has and the
OpenAI SDK doesn't cover."""

import asyncio
from collections.abc import Mapping
from typing import Literal, Self

import httpx
from langfuse import Langfuse
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.logs import shape_of
from app.llm.model import ModelError
from app.llm.tracing import Generation

_DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"
_ROUTING = {"provider": {"data_collection": "deny", "zdr": True}}
"""Only to providers that neither store nor train on what they're sent, as for language models
(ADR 0017). The alpha endpoint took this for Liquid D1.3 Ultra and Gemini Decision 2 (December
2026)."""
_QUESTION = "q"
_TIMEOUT_S = 10.0


class _Noul(BaseModel):
    type: Literal["noul"]
    noul: float


class _Choice(BaseModel):
    type: Literal["choice"]
    probabilities: dict[str, float]


class _Refusal(BaseModel):
    type: Literal["refusal"]


class _Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float | None = None


class _Response(BaseModel):
    answers: dict[str, _Noul | _Choice | _Refusal]
    usage: _Usage | None = None


class OpenRouterDecisions:
    def __init__(
        self,
        http: httpx.AsyncClient,
        api_key: str,
        model_id: str,
        timeout_s: float = _TIMEOUT_S,
        langfuse: Langfuse | None = None,
    ) -> None:
        """With `langfuse`, each decision is traced (ADR 0023)."""
        self._http = http
        self._api_key = api_key
        self._model_id = model_id
        self._timeout_s = timeout_s
        self._langfuse = langfuse

    @classmethod
    def from_settings(
        cls,
        http: httpx.AsyncClient,
        settings: Settings,
        model_id: str,
        langfuse: Langfuse | None = None,
    ) -> Self:
        return cls(
            http,
            settings.openrouter_api_key.get_secret_value(),
            model_id,
            langfuse=langfuse,
        )

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        question = {
            "type": "noul",
            "instructions": instructions,
            "criteria": {"true": true, "false": false},
        }
        return (await self._decided(task, state, question))["true"]

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        question = {"type": "choice", "instructions": instructions, "criteria": dict(criteria)}
        decided = await self._decided(task, state, question)
        return {key: decided.get(key, 0.0) for key in criteria}

    async def _decided(
        self, task: str, state: str, question: Mapping[str, object]
    ) -> dict[str, float]:
        """The probability of each answer to `question`, traced."""
        generation = Generation(
            self._langfuse,
            task=task,
            model_id=self._model_id,
            input={"state": state, "question": question},
        )
        try:
            answer, usage = await self._ask(state, question)
            if isinstance(answer, _Refusal) or answer.type != question["type"]:
                raise ModelError(f"{self._model_id} gave no probability")
        except BaseException as error:
            generation.failed(error)
            raise
        decided = {"true": answer.noul} if isinstance(answer, _Noul) else answer.probabilities
        generation.answered(
            decided,
            tokens={"input": usage.input_tokens, "output": usage.output_tokens} if usage else None,
            cost=usage.cost if usage else None,
        )
        return decided

    async def _ask(
        self, state: str, question: Mapping[str, object]
    ) -> tuple[_Noul | _Choice | _Refusal, _Usage | None]:
        if not self._api_key:
            raise ModelError("OPENROUTER_API_KEY is not set")
        body = {
            "model": self._model_id,
            "state": state,
            "questions": {_QUESTION: question},
            **_ROUTING,
        }
        try:
            async with asyncio.timeout(self._timeout_s):
                response = await self._http.post(
                    _DECISIONS_URL,
                    json=body,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    timeout=self._timeout_s,
                )
            response.raise_for_status()
            parsed = _Response.model_validate_json(response.content)
        except (httpx.HTTPError, TimeoutError) as error:
            raise ModelError(f"{self._model_id} decision failed: {error}") from error
        except ValidationError as error:
            # Its own message quotes the response, which may quote what was asked about.
            raise ModelError(f"{self._model_id} decision didn't parse: {shape_of(error)}") from None
        if _QUESTION not in parsed.answers:
            raise ModelError(f"{self._model_id} didn't answer")
        return parsed.answers[_QUESTION], parsed.usage
