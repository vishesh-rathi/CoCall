from typing import Protocol


class ModelError(RuntimeError):
    """The model could not produce a usable completion."""


class TruncatedOutputError(ModelError):
    def __init__(self, max_output_tokens: int) -> None:
        super().__init__(f"The model's output was cut off at {max_output_tokens} tokens")
        self.max_output_tokens = max_output_tokens


class Model(Protocol):
    """A text-in, text-out language model; each provider sits behind its own adapter."""

    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str: ...
