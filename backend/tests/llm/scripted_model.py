"""A stand-in for the model whose answers a test scripts, recording every request it gets."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.llm import ModelError


@dataclass(frozen=True, slots=True)
class Request:
    system: str
    prompt: str
    schema: type[BaseModel]
    max_output_tokens: int = 0
    task: str = ""


type Script = Callable[[Request], dict[str, Any]]


class ScriptedModel:
    """Answers each request with `script(request)`, validated against the schema asked for.

    A script that raises ModelError makes the answer fail, as a real model's would.
    """

    def __init__(self, script: Script) -> None:
        self._script = script
        self.requests: list[Request] = []

    async def answer[T: BaseModel](
        self, *, task: str, system: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> T:
        request = Request(
            system=system,
            prompt=prompt,
            schema=schema,
            max_output_tokens=max_output_tokens,
            task=task,
        )
        self.requests.append(request)
        return schema.model_validate(self._script(request))


def failing(_request: Request) -> dict[str, Any]:
    raise ModelError("OpenRouter request failed: overloaded")


NO_KEYTERMS = ScriptedModel(lambda _request: {"keyterms": []})
"""The fast model as Materials need it when a test doesn't care about keyterms."""


@dataclass(frozen=True, slots=True)
class StreamRequest:
    system: str
    prompt: str
    task: str = ""


class ScriptedStream:
    """A streaming model that writes `deltas` for every request, recording each; `fail_after`
    raises ModelError once that many deltas are out (0: before any)."""

    def __init__(self, *deltas: str, fail_after: int | None = None, delay_s: float = 0) -> None:
        self.deltas = deltas
        self.fail_after = fail_after
        self.delay_s = delay_s
        self.requests: list[StreamRequest] = []
        self.closed_early = False

    async def stream(
        self, *, task: str, system: str, prompt: str, max_output_tokens: int
    ) -> AsyncGenerator[str]:
        self.requests.append(StreamRequest(system, prompt, task))
        finished = False
        try:
            for n, delta in enumerate(self.deltas):
                if n == self.fail_after:
                    raise ModelError("OpenRouter stream broke off")
                if self.delay_s:
                    await asyncio.sleep(self.delay_s)
                yield delta
            if self.fail_after is not None and self.fail_after >= len(self.deltas):
                raise ModelError("OpenRouter stream broke off")
            finished = True
        finally:
            self.closed_early = not finished
