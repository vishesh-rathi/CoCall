from collections.abc import AsyncGenerator
from typing import Protocol

from pydantic import BaseModel


class ModelError(RuntimeError):
    """The model could not produce a usable answer."""


class Model(Protocol):
    """A language model that answers with an instance of `schema`, validated, or raises.

    `task` names what the request is for, verb first and fixed (`judge-claim`, not the claim): it
    names the request's trace (ADR 0023), so dashboards and evaluators find it by that name."""

    async def answer[T: BaseModel](
        self, *, task: str, system: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> T: ...


class StreamingModel(Protocol):
    """A language model that writes plain text, yielded as it is written: for speech, which can
    start with the first sentence. Raises ModelError, before or while yielding; close it if you stop
    reading early. `task` as for `Model`."""

    def stream(
        self, *, task: str, system: str, prompt: str, max_output_tokens: int
    ) -> AsyncGenerator[str]: ...
